"""Analytics source adapters (mock, YouTube Analytics, Instagram)."""

from app.sources.base import (
    AnalyticsSource,
    AnalyticsSourceError,
    AnalyticsSourceNotConfigured,
    AnalyticsSourceUnavailable,
    VideoMetrics,
)
from app.sources.registry import build_source

__all__ = [
    "AnalyticsSource",
    "AnalyticsSourceError",
    "AnalyticsSourceNotConfigured",
    "AnalyticsSourceUnavailable",
    "VideoMetrics",
    "build_source",
]
