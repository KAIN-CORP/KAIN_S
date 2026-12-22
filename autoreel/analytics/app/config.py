"""Analytics-specific settings (environment prefix ``ANALYTICS_``).

Database, Redis and handoff-storage settings come from the shared
:class:`shared.config.Settings`; this class only carries options that are
unique to the Analytics agent.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class AnalyticsSettings(BaseSettings):
    """Runtime options for collection windows, reports and delivery."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        env_prefix="ANALYTICS_",
    )

    #: "mock" (default, no network) or "live" (platform adapter shells).
    source: str = "mock"
    #: Comma-separated snapshot windows, e.g. "1h,24h,7d".
    windows: str = "1h,24h,7d"
    insights_prefix: str = "insights"
    reports_prefix: str = "reports"

    # Optional Telegram delivery of the weekly report.
    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None

    # Optional email delivery of the weekly report.
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    report_email_from: str | None = None
    report_email_to: str | None = None

    @property
    def window_names(self) -> tuple[str, ...]:
        return tuple(part.strip() for part in self.windows.split(",") if part.strip())


@lru_cache
def get_analytics_settings() -> AnalyticsSettings:
    """Process-wide analytics settings singleton."""
    return AnalyticsSettings()
