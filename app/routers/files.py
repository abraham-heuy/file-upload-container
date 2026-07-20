import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.dependencies import CurrentUser, get_current_user
from app.models import FileMetadata, FileStatus
from app.schemas import (
    CompleteUploadResponse,
    FileOut,
    FileWithDownloadUrl,
    UploadRequest,
    UploadRequestResponse,
)
from app.storage.base import StorageProvider
from app.storage.factory import get_storage_provider
from app.storage.s3 import new_file_id

router = APIRouter(prefix="/files", tags=["files"])


def _get_owned_file(db: Session, file_id: uuid.UUID, user: CurrentUser) -> FileMetadata:
    file = db.get(FileMetadata, file_id)
    if file is None or file.status == FileStatus.deleted:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found")
    if file.user_id != user.user_id:
        # 404, not 403 — don't confirm to a caller that a file ID they
        # don't own actually exists.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found")
    return file


@router.post("/upload-request", response_model=UploadRequestResponse)
def request_upload(
    body: UploadRequest,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: StorageProvider = Depends(get_storage_provider),
) -> UploadRequestResponse:
    """
    Step 1 of an upload. Does NOT accept file bytes — only metadata about
    the file the client intends to send. Returns a short-lived presigned
    URL the client uploads directly to; this server is never in the data
    path.
    """
    if body.content_type not in settings.allowed_content_types_list:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            f"Content-Type {body.content_type!r} is not allowed. "
            f"Allowed: {settings.allowed_content_types_list}",
        )
    if body.size_bytes > settings.max_upload_bytes:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            f"File exceeds max size of {settings.max_upload_bytes} bytes",
        )

    file_id = new_file_id()
    key = storage.build_key(user.user_id, file_id, body.filename)

    presigned = storage.generate_upload_url(
        key=key,
        content_type=body.content_type,
        max_size_bytes=settings.max_upload_bytes,
        expires_in=settings.presigned_url_expiry,
    )

    record = FileMetadata(
        id=uuid.UUID(file_id),
        user_id=user.user_id,
        filename=body.filename,
        content_type=body.content_type,
        size_bytes=body.size_bytes,  # client-claimed; verified on /complete
        storage_key=key,
        provider=settings.storage_provider,
        status=FileStatus.pending,
    )
    db.add(record)
    db.commit()

    return UploadRequestResponse(
        file_id=record.id,
        upload_url=presigned.url,
        upload_fields=presigned.fields,
        expires_in=presigned.expires_in,
    )


@router.post("/{file_id}/complete", response_model=CompleteUploadResponse)
def complete_upload(
    file_id: uuid.UUID,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: StorageProvider = Depends(get_storage_provider),
) -> CompleteUploadResponse:
    """
    Step 2 of an upload, called by the client after it finishes PUTting to
    the presigned URL. Never trusts that claim at face value — HEADs the
    object in storage and only marks the file 'uploaded' if what's
    actually there matches what was promised in step 1.
    """
    file = _get_owned_file(db, file_id, user)

    head = storage.head(file.storage_key)
    if not head.exists:
        file.status = FileStatus.failed
        db.commit()
        return CompleteUploadResponse(
            file=FileOut.model_validate(file),
            verified=False,
            detail="Object not found in storage — upload may not have completed.",
        )

    mismatches = []
    if head.size_bytes is not None and head.size_bytes != file.size_bytes:
        mismatches.append(f"size: expected {file.size_bytes}, got {head.size_bytes}")
    if head.content_type and head.content_type != file.content_type:
        mismatches.append(f"content-type: expected {file.content_type}, got {head.content_type}")

    if mismatches:
        file.status = FileStatus.failed
        db.commit()
        return CompleteUploadResponse(
            file=FileOut.model_validate(file),
            verified=False,
            detail="Verification failed: " + "; ".join(mismatches),
        )

    file.status = FileStatus.uploaded
    if head.size_bytes is not None:
        file.size_bytes = head.size_bytes
    if head.checksum_sha256:
        file.checksum_sha256 = head.checksum_sha256
    db.commit()

    return CompleteUploadResponse(
        file=FileOut.model_validate(file),
        verified=True,
        detail="Upload verified against storage.",
    )


@router.get("", response_model=list[FileOut])
def list_my_files(
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[FileMetadata]:
    return (
        db.query(FileMetadata)
        .filter(FileMetadata.user_id == user.user_id, FileMetadata.status != FileStatus.deleted)
        .order_by(FileMetadata.created_at.desc())
        .all()
    )


@router.get("/{file_id}", response_model=FileWithDownloadUrl)
def get_file(
    file_id: uuid.UUID,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: StorageProvider = Depends(get_storage_provider),
) -> FileWithDownloadUrl:
    """
    Returns metadata plus a fresh presigned download URL. The file bytes
    are fetched by the client directly from storage, not through here.
    """
    file = _get_owned_file(db, file_id, user)
    if file.status != FileStatus.uploaded:
        raise HTTPException(status.HTTP_409_CONFLICT, f"File is not available (status={file.status.value})")

    url = storage.generate_download_url(file.storage_key, settings.presigned_url_expiry)
    return FileWithDownloadUrl(
        **FileOut.model_validate(file).model_dump(),
        download_url=url,
        expires_in=settings.presigned_url_expiry,
    )


@router.delete("/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_file(
    file_id: uuid.UUID,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: StorageProvider = Depends(get_storage_provider),
) -> None:
    file = _get_owned_file(db, file_id, user)
    storage.delete(file.storage_key)
    file.status = FileStatus.deleted
    db.commit()
