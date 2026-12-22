"""The research pipeline: COLLECT -> SCORE -> DEDUPE -> VERIFY -> ANGLE -> BRIEF.

Each stage is a small pure (or injectable) function so it can be unit-tested
without a database, network or Celery worker. ``app.research.run_research``
adds persistence around :func:`run_pipeline`.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import UUID, uuid4

from shared.db.models import Channel
from shared.providers.base import LLMProvider
from shared.schemas import Brief, KeyFact

from app.angle import Angle, generate_angle
from app.briefing import build_brief
from app.config import GathererSettings, get_gatherer_settings
from app.dedupe import DuplicateMatch, find_duplicate
from app.insights import ChannelInsights
from app.scoring import ScoredItem, score_items
from app.sources.base import RawItem, Source
from app.text import normalize_topic, token_set
from app.verify import (
    candidate_claims,
    fallback_fact,
    risk_notes,
    verify_claims,
)

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class CollectionResult:
    """Raw items plus the per-source failures of one collection pass."""

    items: list[RawItem] = field(default_factory=list)
    failures: dict[str, str] = field(default_factory=dict)


async def collect_items(sources: list[Source], channel: Channel) -> CollectionResult:
    """Collect from all sources concurrently; one failure never kills the run."""
    result = CollectionResult()
    outcomes = await asyncio.gather(
        *(source.collect(channel) for source in sources), return_exceptions=True
    )
    for source, outcome in zip(sources, outcomes):
        if isinstance(outcome, BaseException):
            result.failures[source.name] = str(outcome)
            logger.warning(
                "source.collect_failed",
                extra={"source": source.name, "channel_id": str(channel.id), "error": str(outcome)},
            )
            continue
        logger.info(
            "source.collected",
            extra={"source": source.name, "channel_id": str(channel.id), "items": len(outcome)},
        )
        result.items.extend(outcome)
    return result


def select_candidate(
    scored: list[ScoredItem],
    prior_topics: list[str],
    *,
    threshold: float = 0.85,
    max_candidates: int = 10,
) -> tuple[ScoredItem | None, DuplicateMatch | None]:
    """First high-scoring candidate that is not a near-duplicate of history."""
    first_duplicate: DuplicateMatch | None = None
    for candidate in scored[:max_candidates]:
        topic = normalize_topic(candidate.item.title)
        match = find_duplicate(topic, prior_topics, threshold=threshold)
        if match is None:
            return candidate, None
        if first_duplicate is None:
            first_duplicate = match
        logger.info(
            "dedupe.skipped_candidate",
            extra={"topic": topic, "duplicate_of": match.topic, "similarity": match.similarity},
        )
    return None, first_duplicate


@dataclass(frozen=True, slots=True)
class PipelineOutcome:
    """Result of the pure pipeline before persistence."""

    status: str  # "ready" | "skipped"
    reason: str | None = None
    candidate: ScoredItem | None = None
    duplicate: DuplicateMatch | None = None
    topic: str | None = None
    facts: tuple[KeyFact, ...] = ()
    supporting: tuple[RawItem, ...] = ()
    angle: Angle | None = None
    brief: Brief | None = None


def _related_items(topic: str, items: list[RawItem]) -> list[RawItem]:
    topic_tokens = token_set(topic)
    related = [item for item in items if token_set(item.text()) & topic_tokens]
    return related or items[:1]


async def run_pipeline(
    channel: Channel,
    items: list[RawItem],
    prior_topics: list[str],
    *,
    llm: LLMProvider | None = None,
    settings: GathererSettings | None = None,
    now: datetime | None = None,
    insights: ChannelInsights | None = None,
    brief_id: UUID | None = None,
    instruction: str | None = None,
) -> PipelineOutcome:
    """SCORE -> DEDUPE -> VERIFY -> ANGLE -> BRIEF for one channel."""
    settings = settings or get_gatherer_settings()
    now = now or datetime.now(timezone.utc)

    if not items:
        return PipelineOutcome(status="skipped", reason="no_items")

    scored = score_items(items, channel, now=now, insights=insights)
    candidate, duplicate = select_candidate(
        scored,
        prior_topics,
        threshold=settings.dedupe_threshold,
        max_candidates=settings.max_candidates,
    )
    if candidate is None:
        return PipelineOutcome(status="skipped", reason="duplicate_topic", duplicate=duplicate)

    topic = normalize_topic(candidate.item.title)
    related = _related_items(topic, items)
    candidates = candidate_claims(
        topic, related, max_claims=settings.max_claim_candidates
    )
    facts = verify_claims(
        candidates,
        min_domains=settings.min_confirming_domains,
        max_facts=settings.max_key_facts,
    )
    if not facts:
        facts = [fallback_fact(topic, related)]

    angle = await generate_angle(topic, channel, facts, llm=llm, instruction=instruction)
    notes = risk_notes(topic, related)
    brief = build_brief(
        channel=channel,
        topic=topic,
        trend_score=candidate.total,
        key_facts=facts,
        angle=angle,
        risk_notes=notes,
        now=now,
        brief_id=brief_id or uuid4(),
        settings=settings,
    )
    logger.info(
        "pipeline.brief_ready",
        extra={
            "channel_id": str(channel.id),
            "topic": topic,
            "trend_score": brief.trend_score,
            "key_facts": len(facts),
            "confirmed": sum(1 for fact in facts if fact.confidence.value == "confirmed"),
        },
    )
    return PipelineOutcome(
        status="ready",
        candidate=candidate,
        topic=topic,
        facts=tuple(facts),
        supporting=tuple(related),
        angle=angle,
        brief=brief,
    )
