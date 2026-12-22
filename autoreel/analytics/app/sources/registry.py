"""Select an analytics source for a platform from configuration."""

from __future__ import annotations

from collections.abc import Mapping

from app.config import AnalyticsSettings, get_analytics_settings
from app.sources.base import AnalyticsSource, VideoMetrics
from app.sources.instagram import InstagramAnalyticsSource
from app.sources.mock import MockAnalyticsSource
from app.sources.youtube import YouTubeAnalyticsSource
from shared.schemas.common import Platform


def build_source(
    platform: Platform,
    *,
    settings: AnalyticsSettings | None = None,
    overrides: Mapping[str, VideoMetrics] | None = None,
) -> AnalyticsSource:
    """Build the configured source for ``platform``.

    ``ANALYTICS_SOURCE=mock`` (default) never touches the network;
    ``ANALYTICS_SOURCE=live`` selects the platform adapter shell.
    """
    resolved = Platform(platform)
    settings = settings or get_analytics_settings()
    choice = settings.source.strip().lower()

    if choice == "mock":
        return MockAnalyticsSource(resolved, overrides=overrides)
    if choice == "live":
        if resolved is Platform.YOUTUBE:
            return YouTubeAnalyticsSource.from_env()
        if resolved is Platform.INSTAGRAM:
            return InstagramAnalyticsSource.from_env()
    raise ValueError(
        f"Unsupported analytics source {settings.source!r} for platform {resolved.value}"
    )
