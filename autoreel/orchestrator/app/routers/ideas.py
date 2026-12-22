"""Idea triage and the owner's force-make override."""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user, get_storage, require_owner
from app.schemas import IdeaOut, IdeaUpdate, JobOut
from app.services.audit import record_audit
from shared.db.base import utcnow
from shared.db.models import (
    BriefRecord,
    BriefStatus,
    Channel,
    Idea,
    IdeaStatus,
    Job,
    User,
)
from shared.handoff import brief_key, write_model
from shared.schemas import Brief, KeyFact
from shared.schemas.common import ClaimConfidence, VideoFormat
from shared.state_machine import JobState, make_idempotency_key
from shared.storage import HandoffStorage

router = APIRouter(prefix="/api/v1/ideas", tags=["ideas"])


@router.get("", response_model=list[IdeaOut])
def list_ideas(
    channel_id: UUID | None = Query(default=None),
    idea_status: IdeaStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> list[Idea]:
    """Scored ideas, newest first."""
    stmt = select(Idea).order_by(Idea.created_at.desc()).limit(limit)
    if channel_id is not None:
        stmt = stmt.where(Idea.channel_id == channel_id)
    if idea_status is not None:
        stmt = stmt.where(Idea.status == idea_status)
    return list(db.scalars(stmt))


@router.patch("/{idea_id}", response_model=IdeaOut)
def update_idea(
    idea_id: UUID,
    payload: IdeaUpdate,
    db: Session = Depends(get_db),
    owner: User = Depends(require_owner),
) -> Idea:
    """Accept, reject or mark an idea used."""
    idea = db.get(Idea, idea_id)
    if idea is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Idea not found")
    previous = idea.status
    idea.status = payload.status
    record_audit(
        db,
        actor=str(owner.id),
        action="idea.status_changed",
        entity_type="idea",
        entity_id=idea.id,
        details={"from": previous.value, "to": payload.status.value},
    )
    db.commit()
    db.refresh(idea)
    return idea


def _forced_facts(idea: Idea) -> list[KeyFact]:
    """Best-effort facts from the idea's own sources, always unconfirmed."""
    facts: list[KeyFact] = []
    for source in idea.sources[:5]:
        url = source.get("url") if isinstance(source, dict) else None
        title = (source.get("title") if isinstance(source, dict) else None) or idea.topic
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            continue
        try:
            facts.append(
                KeyFact(
                    claim=str(title)[:2000],
                    sources=[url],
                    confidence=ClaimConfidence.UNCONFIRMED,
                )
            )
        except ValidationError:
            continue
    if not facts:
        facts.append(
            KeyFact(
                claim=f"Owner-supplied topic: {idea.topic}",
                sources=[],
                confidence=ClaimConfidence.UNCONFIRMED,
            )
        )
    return facts


@router.post("/{idea_id}/job", response_model=JobOut)
def force_make(
    idea_id: UUID,
    response: Response,
    db: Session = Depends(get_db),
    owner: User = Depends(require_owner),
    storage: HandoffStorage = Depends(get_storage),
) -> Job:
    """Create a job from an idea, bypassing Gatherer verification.

    The brief is valid but explicitly marked unverified in ``risk_notes``, so
    the Tester always sends it to human review. Idempotent per idea.
    """
    idea = db.get(Idea, idea_id)
    if idea is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Idea not found")
    channel = db.get(Channel, idea.channel_id)
    if channel is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")

    key = make_idempotency_key("forced-idea", idea.id)
    existing = db.scalar(select(Job).where(Job.idempotency_key == key))
    if existing is not None:
        response.status_code = status.HTTP_200_OK
        return existing

    brief_id = uuid4()
    brief = Brief(
        brief_id=brief_id,
        channel_id=channel.id,
        format=VideoFormat.SHORT,
        topic=idea.topic,
        angle=f"Owner-forced angle: {idea.topic}",
        hook=idea.topic,
        key_facts=_forced_facts(idea),
        tone=channel.tone or "informative",
        target_length=45,
        visual_suggestions=[],
        keywords=[],
        hashtags=[],
        risk_notes=["FORCED BY OWNER: automated research verification was bypassed"],
        trend_score=max(0.0, min(100.0, idea.score)),
        deadline=utcnow() + timedelta(days=1),
    )
    write_model(storage, brief_key(brief_id), brief)

    # The row id must equal the brief's own id: every consumer addresses the
    # handoff file as briefs/<job.brief_id>.json.
    brief_record = BriefRecord(
        id=brief_id,
        idea_id=idea.id,
        channel_id=channel.id,
        payload=brief.model_dump(mode="json"),
        status=BriefStatus.READY,
    )
    db.add(brief_record)
    db.flush()

    job = Job(
        channel_id=channel.id,
        brief_id=brief_record.id,
        status=JobState.BRIEFED,
        idempotency_key=key,
        payload={"topic": idea.topic, "idea_id": str(idea.id), "forced": True},
    )
    db.add(job)
    idea.status = IdeaStatus.USED
    db.flush()

    record_audit(
        db,
        actor=str(owner.id),
        action="idea.force_made",
        entity_type="job",
        entity_id=job.id,
        details={"idea_id": str(idea.id), "brief_id": str(brief_id), "verified": False},
    )
    db.commit()
    db.refresh(job)
    response.status_code = status.HTTP_201_CREATED
    return job
