"""Collector: window selection, idempotent snapshots, source failures."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.collector import WINDOWS, collect_snapshots, parse_windows, select_due_windows
from app.sources.base import VideoMetrics
from app.sources.mock import MockAnalyticsSource
from app.timeutils import ensure_utc
from shared.db.models import AnalyticsSnapshot, PublishStatus
from tests.factories import NOW, make_channel, make_published_video


def _count(db) -> int:
    return db.scalar(select(func.count()).select_from(AnalyticsSnapshot)) or 0


def test_parse_windows() -> None:
    windows = parse_windows("1h, 24h,7d")
    assert [window.name for window in windows] == ["1h", "24h", "7d"]
    assert windows[2].duration == timedelta(days=7)
    with pytest.raises(ValueError, match="Invalid analytics window"):
        parse_windows("weekly")


def test_select_due_windows() -> None:
    assert select_due_windows(NOW - timedelta(minutes=30), NOW) == []
    assert [window.name for window in select_due_windows(NOW - timedelta(hours=2), NOW)] == [
        "1h"
    ]
    assert [
        window.name for window in select_due_windows(NOW - timedelta(hours=25), NOW)
    ] == ["1h", "24h"]
    assert [
        window.name for window in select_due_windows(NOW - timedelta(days=8), NOW)
    ] == ["1h", "24h", "7d"]


def test_collection_is_idempotent(db) -> None:
    channel = make_channel(db)
    make_published_video(db, channel, published_at=NOW - timedelta(days=2))
    source = MockAnalyticsSource()

    first = collect_snapshots(db, lambda _platform: source, now=NOW)
    assert first.snapshots_created == 2  # 1h + 24h; 7d is not due yet
    assert first.snapshots_skipped == 0
    assert _count(db) == 2

    second = collect_snapshots(db, lambda _platform: source, now=NOW)
    assert second.snapshots_created == 0
    assert second.snapshots_skipped == 2
    assert _count(db) == 2


def test_snapshot_at_marks_the_window(db) -> None:
    channel = make_channel(db)
    _, log = make_published_video(db, channel, published_at=NOW - timedelta(days=2))
    collect_snapshots(db, lambda _platform: MockAnalyticsSource(), now=NOW)

    snapshots = db.scalars(
        select(AnalyticsSnapshot).order_by(AnalyticsSnapshot.snapshot_at)
    ).all()
    published = ensure_utc(log.published_at)
    assert [ensure_utc(snapshot.snapshot_at) for snapshot in snapshots] == [
        published + timedelta(hours=1),
        published + timedelta(hours=24),
    ]


def test_late_run_backfills_all_due_windows(db) -> None:
    channel = make_channel(db)
    make_published_video(db, channel, published_at=NOW - timedelta(days=8))
    result = collect_snapshots(db, lambda _platform: MockAnalyticsSource(), now=NOW)
    assert result.snapshots_created == 3
    assert [window.name for window in WINDOWS] == ["1h", "24h", "7d"]


def test_only_published_logs_are_collected(db) -> None:
    channel = make_channel(db)
    make_published_video(
        db,
        channel,
        published_at=NOW - timedelta(days=2),
        status=PublishStatus.STARTED,
    )
    result = collect_snapshots(db, lambda _platform: MockAnalyticsSource(), now=NOW)
    assert result.snapshots_created == 0
    assert result.videos_scanned == 0
    assert _count(db) == 0


def test_source_failure_is_reported_not_fatal(db) -> None:
    channel = make_channel(db)
    make_published_video(db, channel, published_at=NOW - timedelta(days=2))

    class BrokenSource:
        platform = "youtube"

        def fetch_video_metrics(self, *, url, published_at):
            raise RuntimeError("source exploded")

    result = collect_snapshots(db, lambda _platform: BrokenSource(), now=NOW)
    assert result.snapshots_created == 0
    assert len(result.errors) == 2
    assert "source exploded" in result.errors[0]
    assert _count(db) == 0


def test_metrics_are_stored_from_source(db) -> None:
    channel = make_channel(db)
    _, log = make_published_video(db, channel, published_at=NOW - timedelta(days=2))
    metrics = VideoMetrics(
        views=1234, watch_time_seconds=567.8, likes=12, comments=3, ctr=0.05
    )
    collect_snapshots(
        db,
        lambda _platform: MockAnalyticsSource(overrides={log.url: metrics}),
        now=NOW,
    )
    snapshots = db.scalars(
        select(AnalyticsSnapshot).order_by(AnalyticsSnapshot.snapshot_at)
    ).all()
    assert [(snapshot.views, snapshot.likes, snapshot.ctr) for snapshot in snapshots] == [
        (1234, 12, 0.05),
        (1234, 12, 0.05),
    ]
