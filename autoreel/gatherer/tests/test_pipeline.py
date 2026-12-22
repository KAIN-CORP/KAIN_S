"""End-to-end research runs with mock sources: Idea/Brief/Job + handoff file."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from shared.db.models import AuditLog, BriefRecord, BriefStatus, Idea, Job
from shared.handoff import brief_key, read_model
from shared.providers.mock import MockLLM
from shared.schemas import Brief, ClaimConfidence
from shared.state_machine import JobState

from app.insights import insights_key, load_insights
from app.research import run_research
from app.sources.base import RawItem
from app.sources.mock import MockSource


def raw_items(now: datetime) -> list[RawItem]:
    return [
        RawItem(
            title="Drought evidence at Roanoke colony site",
            url="https://news.example.com/roanoke-drought",
            source="mock",
            summary="Archaeologists describe sediment layers.",
            published_at=now - timedelta(hours=2),
            engagement=900,
            query="mysteries",
        ),
        RawItem(
            title="Drought evidence found in Roanoke colony records",
            url="https://history.example.org/roanoke-records",
            source="mock",
            summary="Archivists re-read the original letters.",
            published_at=now - timedelta(hours=6),
            engagement=400,
            query="mysteries",
        ),
        RawItem(
            title="Roanoke colony lighthouse keeper diary",
            url="https://archive.example.net/roanoke-diary",
            source="mock",
            summary="A keeper's diary mentions the settlers.",
            published_at=now - timedelta(days=2),
            engagement=120,
            query="mysteries",
        ),
    ]


def run_once(db, channel, storage, settings, now, **kwargs):
    return asyncio.run(
        run_research(
            channel.id,
            db,
            sources=[MockSource(raw_items(now))],
            storage=storage,
            settings=settings,
            now=now,
            **kwargs,
        )
    )


def test_end_to_end_creates_idea_brief_job_and_handoff(db, channel, storage, settings, now) -> None:
    result = run_once(db, channel, storage, settings, now)

    assert result.status == "briefed"
    assert result.idea_id and result.brief_id and result.job_id
    assert result.topic and result.trend_score is not None

    idea = db.get(Idea, result.idea_id)
    assert idea is not None
    assert idea.channel_id == channel.id
    assert idea.score == result.trend_score
    assert idea.sources and idea.sources[0]["url"]

    record = db.get(BriefRecord, result.brief_id)
    assert record is not None
    assert record.status is BriefStatus.READY
    assert record.idea_id == idea.id
    assert record.payload["brief_id"] == str(result.brief_id)

    job = db.get(Job, result.job_id)
    assert job is not None
    assert job.status is JobState.BRIEFED
    assert job.brief_id == result.brief_id
    assert job.idempotency_key

    audits = db.scalars(select(AuditLog).where(AuditLog.entity_id == str(job.id))).all()
    assert len(audits) == 1
    assert audits[0].details["from_state"] == "IDEA"
    assert audits[0].details["to_state"] == "BRIEFED"

    # The handoff file is the strict contract and round-trips.
    key = brief_key(result.brief_id)
    assert storage.exists(key)
    brief = read_model(storage, key, Brief)
    assert brief.brief_id == result.brief_id
    assert brief.channel_id == channel.id
    assert 0 <= brief.trend_score <= 100
    assert brief.deadline.tzinfo is not None
    assert any(fact.confidence is ClaimConfidence.CONFIRMED for fact in brief.key_facts)


def test_second_run_dedupes_against_previous_topics(db, channel, storage, settings, now) -> None:
    first = run_once(db, channel, storage, settings, now)
    assert first.status == "briefed"

    duplicate_only = asyncio.run(
        run_research(
            channel.id,
            db,
            sources=[MockSource(raw_items(now)[:1])],
            storage=storage,
            settings=settings,
            now=now + timedelta(hours=1),
        )
    )
    assert duplicate_only.status == "skipped"
    assert duplicate_only.reason == "duplicate_topic"

    assert db.scalar(select(func.count()).select_from(Idea)) == 1
    assert db.scalar(select(func.count()).select_from(BriefRecord)) == 1
    assert db.scalar(select(func.count()).select_from(Job)) == 1


def test_llm_angle_overrides_template(db, channel, storage, settings, now) -> None:
    llm = MockLLM(responses=['{"hook": "LLM hook", "angle": "LLM angle"}'])
    result = run_once(db, channel, storage, settings, now, llm=llm)
    assert result.status == "briefed"
    brief = read_model(storage, brief_key(result.brief_id), Brief)
    assert brief.hook == "LLM hook"
    assert brief.angle == "LLM angle"
    assert llm.calls


def test_invalid_llm_response_falls_back_to_template(db, channel, storage, settings, now) -> None:
    llm = MockLLM(responses=["not json at all"])
    result = run_once(db, channel, storage, settings, now, llm=llm)
    assert result.status == "briefed"
    brief = read_model(storage, brief_key(result.brief_id), Brief)
    assert brief.hook != "not json at all"
    assert brief.hook


def test_learning_loop_insights_are_read_from_storage(channel, storage) -> None:
    payload = {
        "topic_boosts": {"roanoke": 7},
        "avoid_topics": ["celebrity gossip"],
        "top_formats": ["short"],
    }
    storage.write_bytes(insights_key(channel.id), json.dumps(payload).encode("utf-8"))

    insights = load_insights(storage, channel.id)
    assert insights is not None
    assert insights.score_adjustment({"roanoke", "colony"}) == 7
    assert insights.score_adjustment({"celebrity"}) == -15
    assert insights.format_multiplier("short") == 1.05
    assert load_insights(storage, "00000000-0000-0000-0000-000000000000") is None


def test_no_items_skips_cleanly(db, channel, storage, settings, now) -> None:
    result = asyncio.run(
        run_research(
            channel.id,
            db,
            sources=[MockSource([])],
            storage=storage,
            settings=settings,
            now=now,
        )
    )
    assert result.status == "skipped"
    assert result.reason == "no_items"
    assert db.scalar(select(func.count()).select_from(Idea)) == 0


def test_unknown_channel_raises(db, storage, settings, now) -> None:
    from uuid import uuid4

    from app.research import ChannelNotFoundError
    import pytest

    with pytest.raises(ChannelNotFoundError):
        asyncio.run(
            run_research(uuid4(), db, sources=[], storage=storage, settings=settings, now=now)
        )
