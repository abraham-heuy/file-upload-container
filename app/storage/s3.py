"""
Works against real AWS S3 as-is. Also works against any S3-compatible
provider — MinIO, DigitalOcean Spaces, Cloudflare R2, Backblaze B2 — by
setting S3_ENDPOINT_URL in the environment. Nothing in this file changes
between those cases; boto3 just talks to a different endpoint.
"""

import uuid

import boto3
from botocore.client import Config as BotoConfig
from botocore.exceptions import ClientError

from app.config import settings
from app.storage.base import ObjectHead, PresignedUpload, StorageProvider


class S3StorageProvider(StorageProvider):
    def __init__(self) -> None:
        self._bucket = settings.s3_bucket
        self._client = boto3.client(
            "s3",
            region_name=settings.s3_region,
            endpoint_url=settings.s3_endpoint_url or None,
            aws_access_key_id=settings.aws_access_key_id,
            aws_secret_access_key=settings.aws_secret_access_key,
            config=BotoConfig(signature_version="s3v4"),
        )

    def build_key(self, user_id: str, file_id: str, filename: str) -> str:
        # Namespacing by user_id means a presigned URL for user A's key can
        # never be reused to write into user B's namespace, and listing
        # objects per-user is a simple prefix query if you ever need it.
        safe_name = filename.replace("/", "_")
        return f"users/{user_id}/{file_id}-{safe_name}"

    def generate_upload_url(
        self, key: str, content_type: str, max_size_bytes: int, expires_in: int
    ) -> PresignedUpload:
        # Presigned POST (not PUT) because it supports *policy conditions*
        # enforced by S3 itself: exact content-type match and a size range.
        # A client that lies about either gets rejected by S3 before the
        # object is ever stored — this is "Layer 1" validation from the
        # README, and it costs us nothing server-side.
        presigned = self._client.generate_presigned_post(
            Bucket=self._bucket,
            Key=key,
            Fields={"Content-Type": content_type},
            Conditions=[
                {"Content-Type": content_type},
                ["content-length-range", 1, max_size_bytes],
            ],
            ExpiresIn=expires_in,
        )
        return PresignedUpload(
            url=presigned["url"],
            fields=presigned["fields"],
            expires_in=expires_in,
        )

    def generate_download_url(self, key: str, expires_in: int) -> str:
        return self._client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self._bucket, "Key": key},
            ExpiresIn=expires_in,
        )

    def head(self, key: str) -> ObjectHead:
        # This is "Layer 2" validation: don't trust the client's
        # /complete call at face value — ask S3 what's actually there.
        try:
            resp = self._client.head_object(Bucket=self._bucket, Key=key)
        except ClientError as exc:
            if exc.response["Error"]["Code"] in ("404", "NoSuchKey"):
                return ObjectHead(exists=False, size_bytes=None, content_type=None)
            raise

        checksum = resp.get("ChecksumSHA256")
        return ObjectHead(
            exists=True,
            size_bytes=resp.get("ContentLength"),
            content_type=resp.get("ContentType"),
            checksum_sha256=checksum,
        )

    def delete(self, key: str) -> None:
        self._client.delete_object(Bucket=self._bucket, Key=key)


def new_file_id() -> str:
    return str(uuid.uuid4())
