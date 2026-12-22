"""Deterministic, zero-network analytics source for dev and tests."""

from __future__ import annotations

import hashlib
import random
from collections.abc import Mapping
from datetime import datetime

from app.sources.base import VideoMetrics
from shared.schemas.common import Platform


class MockAnalyticsSource:
    """Stable pseudo-random metrics derived from the platform and video URL.

    The same URL always yields the same numbers, which keeps insight and
    report tests reproducible. ``overrides`` maps a URL to exact metrics.
    """

    def __init__(
        self,
        platform: Platform = Platform.YOUTUBE,
        *,
        overrides: Mapping[str, VideoMetrics] | None = None,
        scale: float = 1.0,
    ) -> None:
        self.platform = Platform(platform)
        self._overrides = dict(overrides or {})
        self._scale = scale

    def fetch_video_metrics(self, *, url: str, published_at: datetime) -> VideoMetrics:
        override = self._overrides.get(url)
        if override is not None:
            return override
        digest = hashlib.sha256(f"{self.platform.value}:{url}".encode("utf-8")).digest()
        rng = random.Random(int.from_bytes(digest[:8], "big"))
        views = int(rng.randint(250, 40_000) * self._scale)
        avg_view_seconds = rng.uniform(8, 40)
        likes = int(views * rng.uniform(0.02, 0.07))
        comments = int(likes * rng.uniform(0.02, 0.12))
        return VideoMetrics(
            views=views,
            watch_time_seconds=round(views * avg_view_seconds, 1),
            likes=likes,
            comments=comments,
            ctr=round(rng.uniform(0.02, 0.10), 4),
        )
