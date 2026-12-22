"""Safety rails: daily cap, minimum gap and UTC normalization."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import Session

from shared.db.models import Channel, PublishLog, PublishStatus
from shared.schemas.common import Platform
from shared.state_machine import JobState

from app.safety import (
    DailyCapReached,
    MinimumGapNotElapsed,
    check_rate_limits,
    count_published_today,
)
from tests.conftest import make_job


def _log(db: Session, channel: Channel, published_at: datetime) -> None:
    job = make_job(db, channel, status=JobState.PUBLISHED)
    db.add(
        PublishLog(
            job_id=job.id,
            platform=Platform.YOUTUBE,
            status=PublishStatus.PUBLISHED,
            url="https://youtube.com/watch?v=old",
            screenshots=[],
            published_at=published_at,
        )
    )
    db.commit()


def test_counts_only_successful_publishes_today(db: Session, channel: Channel) -> None:
    now = datetime.now(timezone.utc)
    _log(db, channel, now)
    _log(db, channel, now - timedelta(days=2))  # yesterday: not counted

    assert count_published_today(db, platform=Platform.YOUTUBE, channel_id=channel.id, now=now) == 1


def test_daily_cap_raises(db: Session, channel: Channel) -> None:
    now = datetime.now(timezone.utc)
    _log(db, channel, now - timedelta(hours=2))
    _log(db, channel, now - timedelta(hours=1))

    with pytest.raises(DailyCapReached):
        check_rate_limits(
            db,
            platform=Platform.YOUTUBE,
            channel_id=channel.id,
            daily_cap=2,
            min_gap_minutes=0,
            now=now,
        )


def test_minimum_gap_raises(db: Session, channel: Channel) -> None:
    now = datetime.now(timezone.utc)
    _log(db, channel, now - timedelta(minutes=5))

    with pytest.raises(MinimumGapNotElapsed):
        check_rate_limits(
            db,
            platform=Platform.YOUTUBE,
            channel_id=channel.id,
            daily_cap=10,
            min_gap_minutes=30,
            now=now,
        )


def test_allowed_when_under_limits(db: Session, channel: Channel) -> None:
    now = datetime.now(timezone.utc)
    _log(db, channel, now - timedelta(hours=3))

    decision = check_rate_limits(
        db,
        platform=Platform.YOUTUBE,
        channel_id=channel.id,
        daily_cap=3,
        min_gap_minutes=30,
        now=now,
    )

    assert decision.allowed
    assert decision.published_today == 1
    assert decision.seconds_since_last is not None and decision.seconds_since_last > 3600


def test_naive_sqlite_timestamps_are_treated_as_utc(db: Session, channel: Channel) -> None:
    # SQLite drops tzinfo; the safety check must not crash comparing datetimes.
    naive = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=2)
    _log(db, channel, naive)

    decision = check_rate_limits(
        db,
        platform=Platform.YOUTUBE,
        channel_id=channel.id,
        daily_cap=3,
        min_gap_minutes=30,
    )
    assert decision.allowed
