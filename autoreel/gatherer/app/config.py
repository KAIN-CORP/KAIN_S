"""Gatherer-specific settings.

``shared.config.Settings`` owns database/storage/logging. These knobs are only
used by the research pipeline and are read from ``GATHERER_*`` environment
variables so the service can be tuned without touching shared code.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class GathererSettings(BaseSettings):
    """Tunables for research, dedupe, verification and brief generation."""

    model_config = SettingsConfigDict(
        env_prefix="GATHERER_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    dedupe_threshold: float = 0.85
    recent_topics_limit: int = 100
    max_items_per_source: int = 20
    max_candidates: int = 10
    max_claim_candidates: int = 6
    max_key_facts: int = 5
    min_confirming_domains: int = 2
    brief_deadline_hours: int = 6
    brief_deadline_hours_long: int = 24
    short_target_length: int = 45
    long_target_length: int = 480
    source_timeout_seconds: float = 20.0


@lru_cache
def get_gatherer_settings() -> GathererSettings:
    """Process-wide gatherer settings singleton."""
    return GathererSettings()
