"""Persistence helpers: job/brief/channel loading, audit trail, video rows.

These mirror the orchestrator's service pattern (``record_audit`` +
``transition_job``) without importing the orchestrator package, because every
service is its own deployable app.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from shared.db.models import AuditLog, Channel, Job, Video
from shared.handoff import brief_key, read_model
from shared.schemas import Brief
from shared.schemas.common import VideoFormat
from shared.state_machine import JobState, Transition, apply_transition
from shared.storage import HandoffStorage

from app.channel import ChannelSettings, channel_settings


class JobNotFoundError(Exception):
    """No job with that id."""


class BriefMissingError(Exception):
    """The job has no brief, or its ``brief.json`` is not in storage."""


class ChannelMissingError(Exception):
    """The channel referenced by the job/brief does not exist."""


def ensure_utc(value: datetime) -> datetime:
    """SQLite drops tzinfo; treat stored naive timestamps as UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def record_audit(
    db: Session,
    *,
    actor: str,
    action: str,
    entity_type: str,
    entity_id: UUID | str,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Stage an audit row on the session (the caller's transaction commits it)."""
    entry = AuditLog(
        actor=actor,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id),
        details=details or {},
    )
    db.add(entry)
    return entry


def transition_job(
    db: Session,
    job: Job,
    target: JobState,
    *,
    actor: str,
    reason: str | None = None,
) -> tuple[Job, bool]:
    """Validate + persist one state transition, writing an audit row.

    Repeating the current state is an idempotent no-op (``changed=False``).

    Raises:
        shared.state_machine.InvalidTransition: illegal edge.
        shared.state_machine.RetryLimitExceeded: Creator retry budget used up.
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


def load_job(db: Session, job_id: UUID) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise JobNotFoundError(str(job_id))
    return job


def load_brief(storage: HandoffStorage, job: Job) -> Brief:
    """Read and validate ``briefs/<brief_id>.json`` for a job."""
    if job.brief_id is None:
        raise BriefMissingError(f"Job {job.id} has no brief_id")
    key = brief_key(job.brief_id)
    if not storage.exists(key):
        raise BriefMissingError(f"Brief payload not found at {key}")
    try:
        return read_model(storage, key, Brief)
    except ValidationError as exc:
        raise BriefMissingError(f"Invalid brief payload at {key}: {exc}") from exc


def load_channel(db: Session, channel_id: UUID) -> ChannelSettings:
    channel = db.get(Channel, channel_id)
    if channel is None:
        raise ChannelMissingError(str(channel_id))
    return channel_settings(channel)


def latest_video(db: Session, job_id: UUID) -> Video | None:
    return db.scalar(
        select(Video).where(Video.job_id == job_id).order_by(Video.created_at.desc()).limit(1)
    )


def upsert_video(
    db: Session,
    job: Job,
    *,
    format: VideoFormat,
    file_url: str,
    thumbnail_url: str,
    script: dict[str, Any],
    metadata: dict[str, Any],
    ai_disclosure: bool = True,
) -> Video:
    """Create or refresh the Video row for a job (one row per job in practice)."""
    video = latest_video(db, job.id)
    if video is None:
        video = Video(job_id=job.id, channel_id=job.channel_id)
        db.add(video)
    video.format = format
    video.file_url = file_url
    video.thumbnail_url = thumbnail_url
    video.script = script
    video.metadata_ = metadata
    video.ai_disclosure = ai_disclosure
    db.flush()
    return video


def finalize_handoff(
    db: Session,
    job: Job,
    *,
    video: Video,
    manifest_key: str,
) -> Transition | None:
    """Transition CREATING -> CREATED with an audit row, in one transaction.

    Idempotent: a job already in CREATED only refreshes its Video row.

    Returns:
        The transition record, or ``None`` when the job was already CREATED.
    """
    transition: Transition | None = None
    if JobState(job.status) is not JobState.CREATED:
        transition = apply_transition(
            JobState(job.status),
            JobState.CREATED,
            retry_count=job.retry_count,
            actor="creator",
            reason=f"handoff written: {manifest_key}",
        )
        job.status = transition.to_state
        job.retry_count = transition.retry_count
        record_audit(
            db,
            actor="creator",
            action="job.transition",
            entity_type="job",
            entity_id=job.id,
            details=transition.as_audit_details(),
        )
    db.commit()
    db.refresh(job)
    db.refresh(video)
    return transition
