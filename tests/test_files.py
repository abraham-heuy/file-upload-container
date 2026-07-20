"""
Exercises the full upload -> complete -> download -> delete flow against a
fake in-memory storage backend and an in-memory sqlite db, so it runs with
no AWS or Postgres required. This proves the routing, ownership checks,
and verification logic are correct independent of any real provider.
"""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.dependencies import CurrentUser, get_current_user
from app.main import app
from app.storage.base import ObjectHead, PresignedUpload, StorageProvider
from app.storage.factory import get_storage_provider


class FakeStorageProvider(StorageProvider):
    def __init__(self) -> None:
        self._objects: dict[str, dict] = {}

    def build_key(self, user_id: str, file_id: str, filename: str) -> str:
        return f"users/{user_id}/{file_id}-{filename}"

    def generate_upload_url(self, key, content_type, max_size_bytes, expires_in):
        return PresignedUpload(url=f"https://fake-storage.test/{key}", fields={}, expires_in=expires_in)

    def generate_download_url(self, key, expires_in):
        return f"https://fake-storage.test/{key}?download=1"

    def head(self, key: str) -> ObjectHead:
        obj = self._objects.get(key)
        if not obj:
            return ObjectHead(exists=False, size_bytes=None, content_type=None)
        return ObjectHead(exists=True, size_bytes=obj["size"], content_type=obj["content_type"])

    def delete(self, key: str) -> None:
        self._objects.pop(key, None)

    # test helper — simulates the client's direct upload to storage
    def put_fake_object(self, key: str, size: int, content_type: str) -> None:
        self._objects[key] = {"size": size, "content_type": content_type}


@pytest.fixture()
def client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    TestSession = sessionmaker(bind=engine)

    fake_storage = FakeStorageProvider()

    def override_get_db():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_storage_provider] = lambda: fake_storage
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(user_id="user-123")

    with TestClient(app) as c:
        c.fake_storage = fake_storage  # type: ignore[attr-defined]
        yield c

    app.dependency_overrides.clear()


def test_full_upload_download_delete_flow(client):
    # 1. Request an upload URL
    resp = client.post(
        "/files/upload-request",
        json={"filename": "report.pdf", "content_type": "application/pdf", "size_bytes": 1234},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    file_id = body["file_id"]
    assert body["upload_url"].endswith(f"user-123/{file_id}-report.pdf")

    # 2. Simulate the client uploading directly to storage
    key = f"users/user-123/{file_id}-report.pdf"
    client.fake_storage.put_fake_object(key, size=1234, content_type="application/pdf")

    # 3. Tell the server the upload is done — it verifies against storage
    resp = client.post(f"/files/{file_id}/complete")
    assert resp.status_code == 200, resp.text
    assert resp.json()["verified"] is True
    assert resp.json()["file"]["status"] == "uploaded"

    # 4. Fetch it — should include a download URL
    resp = client.get(f"/files/{file_id}")
    assert resp.status_code == 200
    assert "download_url" in resp.json()

    # 5. List should include it
    resp = client.get("/files")
    assert resp.status_code == 200
    assert any(f["id"] == file_id for f in resp.json())

    # 6. Delete it
    resp = client.delete(f"/files/{file_id}")
    assert resp.status_code == 204

    # 7. It's gone
    resp = client.get(f"/files/{file_id}")
    assert resp.status_code == 404


def test_upload_rejects_disallowed_content_type(client):
    resp = client.post(
        "/files/upload-request",
        json={"filename": "virus.exe", "content_type": "application/x-msdownload", "size_bytes": 100},
    )
    assert resp.status_code == 415


def test_complete_fails_verification_on_size_mismatch(client):
    resp = client.post(
        "/files/upload-request",
        json={"filename": "report.pdf", "content_type": "application/pdf", "size_bytes": 1234},
    )
    file_id = resp.json()["file_id"]

    # Client claims 1234 bytes, but only 50 actually landed in storage
    key = f"users/user-123/{file_id}-report.pdf"
    client.fake_storage.put_fake_object(key, size=50, content_type="application/pdf")

    resp = client.post(f"/files/{file_id}/complete")
    assert resp.status_code == 200
    assert resp.json()["verified"] is False
    assert resp.json()["file"]["status"] == "failed"


def test_cannot_access_another_users_file(client):
    resp = client.post(
        "/files/upload-request",
        json={"filename": "report.pdf", "content_type": "application/pdf", "size_bytes": 10},
    )
    file_id = resp.json()["file_id"]

    app.dependency_overrides[get_current_user] = lambda: CurrentUser(user_id="someone-else")
    resp = client.get(f"/files/{file_id}")
    assert resp.status_code == 404
