"""``run_research``: the persistent service around the research pipeline.

Responsibilities: quota + channel checks, source collection, the pure
pipeline, then persisting Idea / BriefRecord / Job (+ audit log) and writing
``briefs/<brief_id>.json`` to handoff storage.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Sequence
from uuid import UUID

import httpx
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from shared.config import get_settings
from shared.db.models import (
    BriefRecord,
    BriefStatus,
    Channel,
    DailyInstruction,
    Idea,
    IdeaStatus,
    Job,
)
from shared.handoff import brief_key, write_model
from shared.providers.base import LLMProvider, ProviderCapability, ResearchProvider
from shared.providers.factory import resolve_agent_providers
from shared.state_machine import JobState, apply_transition, make_idempotency_key
from shared.storage import HandoffStorage, build_storage

from app.audit import record_audit
from app.config import GathererSettings, get_gatherer_settings
from app.insights import ChannelInsights, load_insights
from app.pipeline import collect_items, run_pipeline
from app.sources.base import Source
from app.sources.factory import build_default_sources
from app.sources.trends import TrendsProvider

logger = logging.getLogger(__name__)


class ChannelNotFoundError(Exception):
    """The requested channel does not exist."""


def todays_instruction(
    db: Session, channel_id: UUID, now: datetime
) -> str | None:
    """Owner instructions for today (channel-specific plus global), joined."""
    rows = db.scalars(
        select(DailyInstruction)
        .where(
            DailyInstruction.is_active.is_(True),
            DailyInstruction.instruction_date == now.date(),
            or_(
                DailyInstruction.channel_id == channel_id,
                DailyInstruction.channel_id.is_(None),
            ),
        )
        .order_by(DailyInstruction.created_at)
    )
    text = "\n".join(row.content for row in rows).strip()
    return text or None


@dataclass(frozen=True, slots=True)
class ResearchResult:
    """Outcome of one research run (serialisable for Celery/API)."""

    status: str  # "briefed" | "skipped"
    channel_id: UUID
    reason: str | None = None
    idea_id: UUID | None = None
    brief_id: UUID | None = None
    job_id: UUID | None = None
    topic: str | None = None
    trend_score: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "reason": self.reason,
            "channel_id": str(self.channel_id),
            "idea_id": str(self.idea_id) if self.idea_id else None,
            "brief_id": str(self.brief_id) if self.brief_id else None,
            "job_id": str(self.job_id) if self.job_id else None,
            "topic": self.topic,
            "trend_score": self.trend_score,
        }


def count_briefs_today(db: Session, channel_id: UUID, now: datetime) -> int:
    """Briefs created for the channel during ``now``'s UTC day."""
    start = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    count = db.scalar(
        select(func.count())
        .select_from(BriefRecord)
        .where(
            BriefRecord.channel_id == channel_id,
            BriefRecord.created_at >= start,
            BriefRecord.created_at < end,
        )
    )
    return int(count or 0)


def recent_topics(db: Session, channel_id: UUID, *, limit: int = 100) -> list[str]:
    """Recent idea topics and brief topics (dedupe window)."""
    topics = list(
        db.scalars(
            select(Idea.topic)
            .where(Idea.channel_id == channel_id)
            .order_by(Idea.created_at.desc())
            .limit(limit)
        )
    )
    for record in db.scalars(
        select(BriefRecord)
        .where(BriefRecord.channel_id == channel_id)
        .order_by(BriefRecord.created_at.desc())
        .limit(limit)
    ):
        topic = (record.payload or {}).get("topic")
        if topic:
            topics.append(str(topic))
    return topics


async def run_research(
    channel_id: UUID,
    db: Session,
    *,
    sources: Sequence[Source] | None = None,
    llm: LLMProvider | None = None,
    research_provider: ResearchProvider | None = None,
    trends_provider: TrendsProvider | None = None,
    storage: HandoffStorage | None = None,
    settings: GathererSettings | None = None,
    now: datetime | None = None,
    client: httpx.AsyncClient | None = None,
    insights: ChannelInsights | None = None,
) -> ResearchResult:
    """Research one channel and persist a ready brief (or skip gracefully)."""
    settings = settings or get_gatherer_settings()
    now = now or datetime.now(timezone.utc)
    channel = db.get(Channel, channel_id)
    if channel is None:
        raise ChannelNotFoundError(str(channel_id))

    logger.info("research.started", extra={"channel_id": str(channel_id)})
    if not channel.is_active:
        logger.info("research.skipped", extra={"channel_id": str(channel_id), "reason": "channel_inactive"})
        return ResearchResult(status="skipped", reason="channel_inactive", channel_id=channel_id)

    used_today = count_briefs_today(db, channel_id, now)
    if used_today >= channel.daily_quota:
        logger.info(
            "research.quota_exhausted",
            extra={"channel_id": str(channel_id), "used": used_today, "quota": channel.daily_quota},
        )
        return ResearchResult(status="skipped", reason="quota_exhausted", channel_id=channel_id)

    storage = storage or build_storage(get_settings())
    if insights is None:
        insights = load_insights(storage, channel_id)
        if insights is not None:
            logger.info("research.insights_loaded", extra={"channel_id": str(channel_id)})

    # Use the agent's configured primary provider when the caller did not
    # inject one (keys come from the vault or environment).
    if llm is None:
        primary_llm = resolve_agent_providers(
            db, agent="gatherer", capability=ProviderCapability.LLM
        ).primary
        if isinstance(primary_llm, LLMProvider):
            llm = primary_llm
    if research_provider is None:
        primary_research = resolve_agent_providers(
            db, agent="gatherer", capability=ProviderCapability.RESEARCH
        ).primary
        if isinstance(primary_research, ResearchProvider):
            research_provider = primary_research

    if sources is None:
        sources = build_default_sources(
            channel,
            settings=settings,
            research_provider=research_provider,
            trends_provider=trends_provider,
            client=client,
        )

    collection = await collect_items(list(sources), channel)
    if not collection.items:
        logger.info("research.skipped", extra={"channel_id": str(channel_id), "reason": "no_items"})
        return ResearchResult(status="skipped", reason="no_items", channel_id=channel_id)

    prior = recent_topics(db, channel_id, limit=settings.recent_topics_limit)
    instruction = todays_instruction(db, channel_id, now)
    outcome = await run_pipeline(
        channel,
        collection.items,
        prior,
        llm=llm,
        settings=settings,
        now=now,
        insights=insights,
        instruction=instruction,
    )
    if outcome.status != "ready" or outcome.brief is None or outcome.candidate is None:
        reason = outcome.reason or "no_brief"
        logger.info("research.skipped", extra={"channel_id": str(channel_id), "reason": reason})
        return ResearchResult(status="skipped", reason=reason, channel_id=channel_id)

    brief = outcome.brief
    topic = outcome.topic or brief.topic
    job_key = make_idempotency_key("gatherer", channel_id, topic.lower())
    existing_job = db.scalar(select(Job).where(Job.idempotency_key == job_key))
    if existing_job is not None and JobState(existing_job.status) is not JobState.IDEA:
        logger.info(
            "research.already_briefed",
            extra={"channel_id": str(channel_id), "job_id": str(existing_job.id)},
        )
        return ResearchResult(
            status="skipped",
            reason="already_briefed",
            channel_id=channel_id,
            job_id=existing_job.id,
            brief_id=existing_job.brief_id,
            topic=topic,
        )

    related = list(outcome.supporting) or [outcome.candidate.item]
    idea = Idea(
        channel_id=channel_id,
        topic=topic,
        score=outcome.candidate.total,
        sources=[
            {
                "title": item.title,
                "url": item.url,
                "source": item.source,
                "published_at": item.published_at.isoformat() if item.published_at else None,
            }
            for item in related
        ],
        status=IdeaStatus.ACCEPTED,
    )

    try:
        db.add(idea)
        db.flush()

        brief_record = BriefRecord(
            id=brief.brief_id,
            idea_id=idea.id,
            channel_id=channel_id,
            payload=brief.model_dump(mode="json"),
            status=BriefStatus.READY,
        )
        db.add(brief_record)
        db.flush()

        if existing_job is None:
            job = Job(
                channel_id=channel_id,
                brief_id=brief.brief_id,
                status=JobState.IDEA,
                idempotency_key=job_key,
                payload={
                    "topic": topic,
                    "idea_id": str(idea.id),
                    "brief_id": str(brief.brief_id),
                    "trend_score": brief.trend_score,
                    "origin": "gatherer",
                },
            )
            db.add(job)
            db.flush()
        else:
            job = existing_job
            job.brief_id = brief.brief_id

        transition = apply_transition(
            JobState(job.status),
            JobState.BRIEFED,
            retry_count=job.retry_count,
            actor="gatherer",
            reason=f"brief {brief.brief_id} ready",
        )
        job.status = transition.to_state
        job.retry_count = transition.retry_count
        record_audit(
            db,
            actor="gatherer",
            action="job.transition",
            entity_type="job",
            entity_id=job.id,
            details=transition.as_audit_details(),
        )

        write_model(storage, brief_key(brief.brief_id), brief)
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("research.persist_failed", extra={"channel_id": str(channel_id)})
        raise

    logger.info(
        "research.briefed",
        extra={
            "channel_id": str(channel_id),
            "idea_id": str(idea.id),
            "brief_id": str(brief.brief_id),
            "job_id": str(job.id),
            "topic": topic,
            "trend_score": brief.trend_score,
        },
    )
    return ResearchResult(
        status="briefed",
        channel_id=channel_id,
        idea_id=idea.id,
        brief_id=brief.brief_id,
        job_id=job.id,
        topic=topic,
        trend_score=brief.trend_score,
    )
