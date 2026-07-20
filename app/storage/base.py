"""
Every storage backend the app talks to implements this interface. Routes
and business logic only ever call methods on `StorageProvider` — never on
boto3 or any SDK directly — so swapping S3 for something else later means
writing one new class here, not touching app/routers/files.py.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class PresignedUpload:
    url: str
    fields: dict[str, str]
    expires_in: int


@dataclass
class ObjectHead:
    """What we can confirm actually landed in storage, independent of what
    the client *claimed* when it asked for an upload URL."""

    exists: bool
    size_bytes: int | None
    content_type: str | None
    checksum_sha256: str | None = None


class StorageProvider(ABC):
    @abstractmethod
    def build_key(self, user_id: str, file_id: str, filename: str) -> str:
        """Deterministic object key for a file, namespaced by user so one
        tenant can never guess or collide with another's key."""

    @abstractmethod
    def generate_upload_url(
        self, key: str, content_type: str, max_size_bytes: int, expires_in: int
    ) -> PresignedUpload:
        """A short-lived credential the client can use to upload directly
        to storage. Implementations should enforce content-type and size
        as policy conditions where the backend supports it, so bad uploads
        are rejected by the storage layer itself."""

    @abstractmethod
    def generate_download_url(self, key: str, expires_in: int) -> str:
        """A short-lived URL the client can use to download directly from
        storage."""

    @abstractmethod
    def head(self, key: str) -> ObjectHead:
        """Ask storage what's actually there — used to verify a client's
        'upload complete' claim before trusting it."""

    @abstractmethod
    def delete(self, key: str) -> None:
        ...
