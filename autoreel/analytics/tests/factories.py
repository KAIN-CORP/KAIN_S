"""Shared builders for the analytics test suite."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy.orm import Session

from shared.db.models import (
    AnalyticsSnapshot,
    Channel,
    Job,
    PublishLog,
    PublishStatus,
    Video,
    VideoStatus,
)
from shared.schemas.common import Platform, VideoFormat
from shared.state_machine import JobState

#: Fixed clock used by deterministic tests (Sunday 2026-12-13 12:00 UTC).
NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)


def make_channel(db: Session, name: str = "Mystery Channel", niche: str = "mysteries") -> Channel:
    channel = Channel(
        name=name,
        niche=niche,
        audience="curious viewers",
        tone="calm",
        language="en",
    )
    db.add(channel)
    db.commit()
    db.refresh(channel)
    return channel


def make_published_video(
    db: Session,
    channel: Channel,
    *,
    published_at: datetime = NOW - timedelta(days=2),
    platform: Platform = Platform.YOUTUBE,
    url: str | None = None,
    metadata: dict | None = None,
    status: PublishStatus = PublishStatus.PUBLISHED,
) -> tuple[Video, PublishLog]:
    job = Job(
        channel_id=channel.id,
        status=JobState.PUBLISHED,
        idempotency_key=f"job-{uuid4()}",
    )
    db.add(job)
    db.flush()
    video = Video(
        job_id=job.id,
        channel_id=channel.id,
        format=VideoFormat.SHORT,
        file_url="ready_test/video.mp4",
        metadata_=dict(metadata or {}),
        status=VideoStatus.APPROVED,
    )
    db.add(video)
    db.flush()
    log = PublishLog(
        job_id=job.id,
        platform=platform,
        url=url or f"https://example.test/watch/{job.id}",
        status=status,
        published_at=published_at,
    )
    db.add(log)
    db.commit()
    db.refresh(video)
    db.refresh(log)
    return video, log


def add_snapshot(
    db: Session,
    video: Video,
    *,
    views: int,
    platform: Platform = Platform.YOUTUBE,
    watch_time_seconds: float = 0.0,
    likes: int = 0,
    comments: int = 0,
    ctr: float = 0.0,
    snapshot_at: datetime = NOW - timedelta(days=1),
) -> AnalyticsSnapshot:
    snapshot = AnalyticsSnapshot(
        video_id=video.id,
        platform=platform,
        views=views,
        watch_time_seconds=watch_time_seconds,
        likes=likes,
        comments=comments,
        ctr=ctr,
        snapshot_at=snapshot_at,
    )
    db.add(snapshot)
    db.commit()
    db.refresh(snapshot)
    return snapshot
