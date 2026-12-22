"""Analytics source contract.

A source answers one question: what are the current cumulative metrics for a
published video? Real platform adapters live next to this module.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from shared.schemas.common import Platform


class AnalyticsSourceError(Exception):
    """Base class for analytics source failures."""


class AnalyticsSourceNotConfigured(AnalyticsSourceError):
    """Credentials or platform configuration are missing."""


class AnalyticsSourceUnavailable(AnalyticsSourceError):
    """The adapter exists but cannot serve requests yet."""


@dataclass(frozen=True, slots=True)
class VideoMetrics:
    """Cumulative metrics for one published video.

    ``ctr`` is a fraction (0.05 means 5%), matching the ``analytics`` table.
    """

    views: int = 0
    watch_time_seconds: float = 0.0
    likes: int = 0
    comments: int = 0
    ctr: float = 0.0


class AnalyticsSource(Protocol):
    """Minimal interface the collector depends on."""

    platform: Platform

    def fetch_video_metrics(self, *, url: str, published_at: datetime) -> VideoMetrics:
        """Return cumulative metrics for ``url`` as of now."""
        ...
