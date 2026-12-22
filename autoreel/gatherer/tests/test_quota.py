"""Daily brief quota: exhausted channels are skipped, the next day recovers."""

from __future__ import annotations

import asyncio
from datetime import timedelta

from sqlalchemy import func, select

from shared.db.models import BriefRecord, BriefStatus, Idea

from app.research import count_briefs_today, run_research
from app.sources.base import RawItem
from app.sources.mock import MockSource


def items(now) -> list[RawItem]:
    return [
        RawItem(
            title="Lighthouse mystery on the haunted coast",
            url="https://news.example.com/lighthouse",
            source="mock",
            summary="Keepers report strange lights.",
            published_at=now,
            engagement=300,
            query="mysteries",
        )
    ]


def test_quota_exhausted_skips_and_next_day_recovers(db, channel, storage, settings, now) -> None:
    channel.daily_quota = 1
    db.add(
        BriefRecord(
            channel_id=channel.id,
            payload={"topic": "Yesterday's brief"},
            status=BriefStatus.READY,
            created_at=now,
        )
    )
    db.commit()
    assert count_briefs_today(db, channel.id, now) == 1

    blocked = asyncio.run(
        run_research(
            channel.id,
            db,
            sources=[MockSource(items(now))],
            storage=storage,
            settings=settings,
            now=now,
        )
    )
    assert blocked.status == "skipped"
    assert blocked.reason == "quota_exhausted"
    assert db.scalar(select(func.count()).select_from(Idea)) == 0

    tomorrow = now + timedelta(days=1)
    allowed = asyncio.run(
        run_research(
            channel.id,
            db,
            sources=[MockSource(items(tomorrow))],
            storage=storage,
            settings=settings,
            now=tomorrow,
        )
    )
    assert allowed.status == "briefed"
    assert db.scalar(select(func.count()).select_from(Idea)) == 1


def test_quota_counts_only_the_channel(db, channel, storage, settings, now) -> None:
    from shared.db.models import Channel

    other = Channel(
        name="Other Channel",
        niche="history",
        audience="readers",
        tone="calm",
        daily_quota=1,
        posting_schedule={},
        banned_topics=[],
    )
    db.add(other)
    db.flush()
    db.add(
        BriefRecord(
            channel_id=other.id,
            payload={},
            status=BriefStatus.READY,
            created_at=now,
        )
    )
    db.commit()
    assert count_briefs_today(db, channel.id, now) == 0
    assert count_briefs_today(db, other.id, now) == 1
