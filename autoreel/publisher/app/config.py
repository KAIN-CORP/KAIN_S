"""Publisher-specific settings.

Shared settings (database, Redis, handoff storage) live in
``shared.config.Settings``; this class only adds what the browser agent needs.
All values can be overridden with ``PUBLISHER_*`` environment variables.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class PublisherSettings(BaseSettings):
    """Runtime knobs for the Publisher service."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="PUBLISHER_",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
    )

    # Browser
    browser: str = "playwright"  # "playwright" or "mock"
    headless: bool = True
    profiles_dir: Path = Path("profiles")
    screenshots_dir: Path = Path("screenshots")

    # Vision loop limits
    vision_provider: str = "mock"
    vision_api_key: str | None = None
    max_actions: int = 40
    job_timeout_seconds: int = 900

    # Live-mode switch: while off, every automatic or queued publish is forced
    # into a dry run. Keep it off until a test account has been validated.
    live_mode: bool = False

    # Safety rails (deliberately conservative defaults)
    daily_post_cap: int = 1
    min_gap_minutes: int = 120

    # Deferral (cap / gap) retry delay for the worker
    defer_retry_seconds: int = 900

    # Periodic tick that scans ready/ for due manifests
    tick_interval_seconds: float = 60.0
    tick_batch_limit: int = 25

    # Alerts (Telegram optional; structured log is always emitted)
    telegram_bot_token: str | None = Field(default=None, validation_alias="TELEGRAM_BOT_TOKEN")
    telegram_chat_id: str | None = Field(default=None, validation_alias="TELEGRAM_CHAT_ID")
    alert_timeout_seconds: float = 5.0


@lru_cache
def get_publisher_settings() -> PublisherSettings:
    """Process-wide Publisher settings singleton."""
    return PublisherSettings()
