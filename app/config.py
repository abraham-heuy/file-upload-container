from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Database
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/file_registry"

    # Storage provider selection — see app/storage/factory.py
    storage_provider: str = "s3"
    s3_bucket: str = "my-app-files"
    s3_region: str = "us-east-1"
    s3_endpoint_url: str | None = None
    aws_access_key_id: str | None = None
    aws_secret_access_key: str | None = None

    # Upload constraints
    max_upload_bytes: int = 25 * 1024 * 1024
    allowed_content_types: str = "application/pdf,image/png,image/jpeg,image/webp,text/csv,application/json"

    # Presigned URL lifetime
    presigned_url_expiry: int = 300

    # Auth
    auth_mode: str = "header"  # "header" (dev) or "introspect" (production)
    auth_introspect_url: str = "http://auth-container:8000/introspect"

    @property
    def allowed_content_types_list(self) -> list[str]:
        return [c.strip() for c in self.allowed_content_types.split(",") if c.strip()]


settings = Settings()
