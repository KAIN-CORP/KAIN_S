"""Instagram (Graph API) analytics adapter shell.

Same policy as the YouTube shell: no invented endpoints or payloads. Without
an access token it reports "not configured"; with one it explains that the
adapter still has to be implemented against the official Graph API.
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


class InstagramAnalyticsSource:
    platform = Platform.INSTAGRAM
    name = "instagram_graph"
    required_env = ("INSTAGRAM_ACCESS_TOKEN", "INSTAGRAM_BUSINESS_ACCOUNT_ID")

    def __init__(
        self,
        *,
        access_token: str | None = None,
        business_account_id: str | None = None,
    ) -> None:
        self._access_token = access_token
        self._business_account_id = business_account_id

    @classmethod
    def from_env(cls) -> "InstagramAnalyticsSource":
        return cls(
            access_token=os.environ.get("INSTAGRAM_ACCESS_TOKEN"),
            business_account_id=os.environ.get("INSTAGRAM_BUSINESS_ACCOUNT_ID"),
        )

    @property
    def configured(self) -> bool:
        return bool(self._access_token and self._business_account_id)

    def fetch_video_metrics(self, *, url: str, published_at: datetime) -> VideoMetrics:
        if not self.configured:
            raise AnalyticsSourceNotConfigured(
                "Instagram analytics is not configured: set INSTAGRAM_ACCESS_TOKEN "
                "and INSTAGRAM_BUSINESS_ACCOUNT_ID."
            )
        raise AnalyticsSourceUnavailable(
            "Instagram analytics adapter is a shell: implement the official "
            "Graph API media insights query once credentials are available."
        )
