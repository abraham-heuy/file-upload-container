import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models import FileStatus


class UploadRequest(BaseModel):
    filename: str = Field(..., max_length=512)
    content_type: str = Field(..., max_length=128)
    size_bytes: int = Field(..., gt=0)


class UploadRequestResponse(BaseModel):
    file_id: uuid.UUID
    upload_url: str
    # Form fields the client must include alongside the file when POSTing
    # to `upload_url` (S3 presigned POST). The client should not need to
    # know or care what's in here — it just forwards them verbatim.
    upload_fields: dict[str, str]
    expires_in: int


class FileOut(BaseModel):
    id: uuid.UUID
    filename: str
    content_type: str
    size_bytes: int | None
    status: FileStatus
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class FileWithDownloadUrl(FileOut):
    download_url: str
    expires_in: int


class CompleteUploadResponse(BaseModel):
    file: FileOut
    verified: bool
    detail: str
