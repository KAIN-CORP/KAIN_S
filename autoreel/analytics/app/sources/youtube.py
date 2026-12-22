"""YouTube Analytics adapter shell.

Deliberately no vendor HTTP calls yet: the official YouTube Analytics API
needs OAuth credentials, a channel id and quota that are unavailable in this
environment. The shell keeps the collector interface stable and fails with a
clear message instead of guessing request details.
"""

from __future__ import annotations

import os
from datetime import datetime

from app.sources.base import (
    AnalyticsSourceNotConfigured,
    AnalyticsSourceUnavailable,
    VideoMetrics,
)
from shared.schemas.common import Platform


class YouTubeAnalyticsSource:
    platform = Platform.YOUTUBE
    name = "youtube_analytics"
    required_env = ("YOUTUBE_API_KEY", "YOUTUBE_CHANNEL_ID")

    def __init__(
        self,
        *,
        api_key: str | None = None,
        channel_id: str | None = None,
        oauth_refresh_token: str | None = None,
    ) -> None:
        self._api_key = api_key
        self._channel_id = channel_id
        self._oauth_refresh_token = oauth_refresh_token

    @classmethod
    def from_env(cls) -> "YouTubeAnalyticsSource":
        return cls(
            api_key=os.environ.get("YOUTUBE_API_KEY"),
            channel_id=os.environ.get("YOUTUBE_CHANNEL_ID"),
            oauth_refresh_token=os.environ.get("YOUTUBE_OAUTH_REFRESH_TOKEN"),
        )

    @property
    def configured(self) -> bool:
        return bool(self._api_key and self._channel_id)

    def fetch_video_metrics(self, *, url: str, published_at: datetime) -> VideoMetrics:
        if not self.configured:
            raise AnalyticsSourceNotConfigured(
                "YouTube Analytics is not configured: set YOUTUBE_API_KEY and "
                "YOUTUBE_CHANNEL_ID (plus OAuth credentials if your app requires them)."
            )
        raise AnalyticsSourceUnavailable(
            "YouTube Analytics adapter is a shell: implement the official "
            "YouTube Analytics API query once credentials and quota are available."
        )
