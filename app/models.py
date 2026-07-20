import enum
import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Enum, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class FileStatus(str, enum.Enum):
    pending = "pending"      # metadata row created, upload URL issued, bytes not confirmed yet
    uploaded = "uploaded"    # server verified the object exists in storage and matches
    failed = "failed"        # client reported failure, or verification failed
    deleted = "deleted"      # soft-deleted; storage object removed


class FileMetadata(Base):
    """
    One row per file. This table only ever holds metadata — filename,
    ownership, where the bytes live — never the bytes themselves.
    """

    __tablename__ = "file_metadata"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)

    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    # Where this object lives in the storage provider. `provider` lets you
    # run multiple providers side by side (e.g. mid-migration from S3 to R2)
    # without ambiguity about which one to ask.
    storage_key: Mapped[str] = mapped_column(String(1024), nullable=False, unique=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)

    status: Mapped[FileStatus] = mapped_column(
        Enum(FileStatus, name="file_status"), default=FileStatus.pending, nullable=False
    )
    checksum_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
