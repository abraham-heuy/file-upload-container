"""
The one place that reads STORAGE_PROVIDER and decides which implementation
to hand back. To add a new backend: write a class implementing
StorageProvider in this package, register it in _PROVIDERS below, and set
STORAGE_PROVIDER=<name> in the environment. Nothing else in the app needs
to know a new provider exists.
"""

from functools import lru_cache

from app.config import settings
from app.storage.base import StorageProvider
from app.storage.s3 import S3StorageProvider

_PROVIDERS: dict[str, type[StorageProvider]] = {
    "s3": S3StorageProvider,
    # "gcs": GCSStorageProvider,       # add when needed
    # "azure_blob": AzureBlobProvider, # add when needed
}


@lru_cache
def get_storage_provider() -> StorageProvider:
    try:
        provider_cls = _PROVIDERS[settings.storage_provider]
    except KeyError as exc:
        raise ValueError(
            f"Unknown STORAGE_PROVIDER={settings.storage_provider!r}. "
            f"Available: {list(_PROVIDERS)}"
        ) from exc
    return provider_cls()
