"""Typed application settings shared by all services.

Values come from environment variables (case-insensitive) or a local ``.env``
file. The same names are used in ``docker-compose.yml`` and ``.env.example``.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_INSECURE_JWT_VALUES = {
    "dev-only-insecure-secret",
    "dev-only-insecure-secret-change-me-32b",
    "replace-me-with-a-long-random-string",
}


class Settings(BaseSettings):
    """Runtime configuration for AutoReel services."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
    )

    env: str = Field(default="dev", validation_alias="AUTOREEL_ENV")
    log_level: str = "INFO"

    database_url: str = "postgresql+psycopg://autoreel:autoreel@localhost:5432/autoreel"
    redis_url: str = "redis://localhost:6379/0"

    jwt_secret: str = "dev-only-insecure-secret-change-me-32b"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    cors_origins: str = "http://localhost:3000"
    # Agent APIs are internal. Enable this (Compose does) to require the same
    # bearer JWT that the dashboard already holds.
    require_service_auth: bool = False

    # Base64-encoded 32-byte AES-GCM key for the secrets vault. When unset, the
    # vault endpoints refuse to operate instead of falling back to a weak key.
    master_key: str | None = Field(default=None, validation_alias="AUTOREEL_MASTER_KEY")
    secrets_key_version: int = 1
    provider_timeout_seconds: float = 30.0

    seed_owner_email: str = "owner@autoreel.local"
    seed_owner_password: str = "change-me-before-first-run"

    # "local" uses HANDOFF_DIR (a shared volume in dev); "s3" uses the
    # S3-compatible settings below (MinIO locally, Cloudflare R2 in production).
    storage_backend: str = "local"
    handoff_dir: str = "./handoff"
    s3_endpoint_url: str = "http://localhost:9000"
    s3_access_key: str = "minioadmin"
    s3_secret_key: str = "minioadmin"
    s3_bucket: str = "autoreel"
    s3_region: str = "auto"

    # Alert delivery (log-only when unset)
    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None
    smtp_url: str | None = None
    alert_email: str | None = None

    @property
    def cors_origin_list(self) -> list[str]:
        """CORS origins as a list (comma-separated in the environment)."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def is_production(self) -> bool:
        return self.env.lower() in {"prod", "production"}

    @model_validator(mode="after")
    def _reject_insecure_production_secrets(self) -> "Settings":
        if self.is_production:
            if self.jwt_secret in _INSECURE_JWT_VALUES or len(self.jwt_secret) < 32:
                raise ValueError(
                    "JWT_SECRET must be a unique random string of at least 32 characters in production"
                )
            if self.seed_owner_password == "change-me-before-first-run":
                raise ValueError("SEED_OWNER_PASSWORD must be changed in production")
        return self


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings singleton."""
    return Settings()
