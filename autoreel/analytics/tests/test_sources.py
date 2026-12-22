"""Source abstraction: deterministic mock, adapter shells, registry."""

from __future__ import annotations

import pytest

from app.config import AnalyticsSettings
from app.sources.base import AnalyticsSourceNotConfigured, VideoMetrics
from app.sources.instagram import InstagramAnalyticsSource
from app.sources.mock import MockAnalyticsSource
from app.sources.registry import build_source
from app.sources.youtube import YouTubeAnalyticsSource
from shared.schemas.common import Platform
from tests.factories import NOW


def test_mock_source_is_deterministic() -> None:
    source = MockAnalyticsSource(Platform.YOUTUBE)
    first = source.fetch_video_metrics(url="https://youtu.be/abc", published_at=NOW)
    second = source.fetch_video_metrics(url="https://youtu.be/abc", published_at=NOW)
    assert first == second
    assert first.views > 0
    assert first.watch_time_seconds > 0
    assert 0 < first.ctr < 1
    assert first.likes <= first.views


def test_mock_source_platform_changes_metrics() -> None:
    youtube = MockAnalyticsSource(Platform.YOUTUBE).fetch_video_metrics(
        url="https://example.test/v", published_at=NOW
    )
    instagram = MockAnalyticsSource(Platform.INSTAGRAM).fetch_video_metrics(
        url="https://example.test/v", published_at=NOW
    )
    assert youtube != instagram


def test_mock_source_overrides() -> None:
    metrics = VideoMetrics(views=10, watch_time_seconds=20.0, likes=1, comments=0, ctr=0.1)
    source = MockAnalyticsSource(overrides={"https://example.test/v": metrics})
    assert (
        source.fetch_video_metrics(url="https://example.test/v", published_at=NOW) == metrics
    )


def test_youtube_source_requires_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    monkeypatch.delenv("YOUTUBE_CHANNEL_ID", raising=False)
    source = YouTubeAnalyticsSource.from_env()
    assert source.platform is Platform.YOUTUBE
    with pytest.raises(AnalyticsSourceNotConfigured, match="not configured"):
        source.fetch_video_metrics(url="https://youtu.be/abc", published_at=NOW)


def test_instagram_source_requires_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INSTAGRAM_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("INSTAGRAM_BUSINESS_ACCOUNT_ID", raising=False)
    source = InstagramAnalyticsSource.from_env()
    assert source.platform is Platform.INSTAGRAM
    with pytest.raises(AnalyticsSourceNotConfigured, match="not configured"):
        source.fetch_video_metrics(url="https://instagram.com/p/abc", published_at=NOW)


def test_registry_defaults_to_mock() -> None:
    source = build_source(Platform.YOUTUBE, settings=AnalyticsSettings(source="mock"))
    assert isinstance(source, MockAnalyticsSource)
    assert source.platform is Platform.YOUTUBE


def test_registry_rejects_unknown_source() -> None:
    with pytest.raises(ValueError, match="Unsupported analytics source"):
        build_source(Platform.YOUTUBE, settings=AnalyticsSettings(source="carrier-pigeon"))
