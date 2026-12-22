"""Job business logic: idempotent creation, validated transitions, stats."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.services.audit import record_audit
from app.schemas import JobStats
from shared.db.models import BriefRecord, Channel, Job
from shared.state_machine import (
    STAGE_BY_STATE,
    JobState,
    PipelineStage,
    apply_transition,
    make_idempotency_key,
)


class ChannelNotFoundError(Exception):
    """The requested channel does not exist."""


class BriefNotFoundError(Exception):
    """The requested brief does not exist."""


def create_job(
    db: Session,
    *,
    channel_id: UUID,
    brief_id: UUID | None,
    payload: dict[str, Any],
    actor: str,
    idempotency_key: str | None = None,
) -> tuple[Job, bool]:
    """Create a job, or return the existing one for a repeated idempotency key.

    Returns:
        ``(job, created)`` -- ``created`` is False for an idempotent replay.
    """
    key = idempotency_key or make_idempotency_key(
        "job", channel_id, brief_id or "", payload.get("topic", "")
    )

    existing = db.scalar(select(Job).where(Job.idempotency_key == key))
    if existing is not None:
        return existing, False

    if db.get(Channel, channel_id) is None:
        raise ChannelNotFoundError(str(channel_id))
    if brief_id is not None and db.get(BriefRecord, brief_id) is None:
        raise BriefNotFoundError(str(brief_id))

    job = Job(
        channel_id=channel_id,
        brief_id=brief_id,
        status=JobState.IDEA,
        idempotency_key=key,
        payload=payload,
    )
    db.add(job)
    db.flush()
    record_audit(
        db,
        actor=actor,
        action="job.created",
        entity_type="job",
        entity_id=job.id,
        details={"status": JobState.IDEA.value, "idempotency_key": key},
    )
    try:
        db.commit()
    except IntegrityError:
        # Two concurrent requests with the same key: return the winner.
        db.rollback()
        existing = db.scalar(select(Job).where(Job.idempotency_key == key))
        if existing is not None:
            return existing, False
        raise
    db.refresh(job)
    return job, True


def transition_job(
    db: Session,
    job: Job,
    target: JobState,
    *,
    actor: str,
    reason: str | None = None,
) -> tuple[Job, bool]:
    """Validate and persist a state transition, writing an audit row.

    Repeating the current state is an idempotent no-op (returns ``changed=False``).

    Raises:
        shared.state_machine.InvalidTransition: Illegal edge.
        shared.state_machine.RetryLimitExceeded: Creator retry budget exhausted.
    """
    target = JobState(target)
    if JobState(job.status) is target:
        return job, False

    transition = apply_transition(
        JobState(job.status),
        target,
        retry_count=job.retry_count,
        actor=actor,
        reason=reason,
    )
    job.status = transition.to_state
    job.retry_count = transition.retry_count
    record_audit(
        db,
        actor=actor,
        action="job.transition",
        entity_type="job",
        entity_id=job.id,
        details=transition.as_audit_details(),
    )
    db.commit()
    db.refresh(job)
    return job, True


def job_stats(db: Session) -> JobStats:
    """Counts per status and per pipeline stage for the dashboard board."""
    by_status = {state.value: 0 for state in JobState}
    for status, count in db.execute(
        select(Job.status, func.count()).group_by(Job.status)
    ).all():
        by_status[JobState(status).value] = int(count)

    pipeline = {stage.value: 0 for stage in PipelineStage}
    for state, stage in STAGE_BY_STATE.items():
        pipeline[stage.value] += by_status[state.value]

    return JobStats(total=sum(by_status.values()), by_status=by_status, pipeline=pipeline)
