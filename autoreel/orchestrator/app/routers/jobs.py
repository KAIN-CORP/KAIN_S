"""Job endpoints: creation, listing, stats and validated transitions."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user, require_owner
from app.schemas import AuditOut, JobCreate, JobOut, JobStats, JobTransitionRequest
from app.services.jobs import (
    BriefNotFoundError,
    ChannelNotFoundError,
    create_job,
    job_stats,
    transition_job,
)
from shared.db.models import AuditLog, Job, User
from shared.state_machine import InvalidTransition, JobState, RetryLimitExceeded

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])


@router.get("", response_model=list[JobOut])
def list_jobs(
    status_filter: JobState | None = Query(default=None, alias="status"),
    channel_id: UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> list[Job]:
    """List jobs, newest first, optionally filtered by status or channel."""
    stmt = select(Job).order_by(Job.created_at.desc()).limit(limit).offset(offset)
    if status_filter is not None:
        stmt = stmt.where(Job.status == status_filter)
    if channel_id is not None:
        stmt = stmt.where(Job.channel_id == channel_id)
    return list(db.scalars(stmt))


@router.post("", response_model=JobOut)
def create(
    payload: JobCreate,
    response: Response,
    db: Session = Depends(get_db),
    owner: User = Depends(require_owner),
) -> Job:
    """Create a job in IDEA. Replaying the same idempotency key returns the original."""
    try:
        job, created = create_job(
            db,
            channel_id=payload.channel_id,
            brief_id=payload.brief_id,
            payload=payload.payload,
            actor=str(owner.id),
            idempotency_key=payload.idempotency_key,
        )
    except ChannelNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found") from exc
    except BriefNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Brief not found") from exc
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return job


@router.get("/stats", response_model=JobStats)
def stats(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> JobStats:
    """Pipeline counts for the dashboard board."""
    return job_stats(db)


@router.get("/{job_id}", response_model=JobOut)
def get_job(
    job_id: UUID,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Job:
    """Fetch one job."""
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return job


@router.get("/{job_id}/audit", response_model=list[AuditOut])
def get_job_audit(
    job_id: UUID,
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> list[AuditLog]:
    """Full audit trail for one job (newest first)."""
    if db.get(Job, job_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return list(
        db.scalars(
            select(AuditLog)
            .where(AuditLog.entity_type == "job", AuditLog.entity_id == str(job_id))
            .order_by(AuditLog.created_at.desc())
            .limit(limit)
        )
    )


@router.post("/{job_id}/transition", response_model=JobOut)
def transition(
    job_id: UUID,
    payload: JobTransitionRequest,
    db: Session = Depends(get_db),
    owner: User = Depends(require_owner),
) -> Job:
    """Move a job to a new state (validated, audited, idempotent on repeat)."""
    job = db.scalar(select(Job).where(Job.id == job_id).with_for_update())
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    try:
        job, _changed = transition_job(
            db, job, payload.target, actor=str(owner.id), reason=payload.reason
        )
    except InvalidTransition as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "invalid_transition",
                "message": str(exc),
                "from": exc.current.value,
                "to": exc.target.value,
            },
        ) from exc
    except RetryLimitExceeded as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "retry_limit_exceeded",
                "message": str(exc),
                "retry_count": exc.retry_count,
                "limit": exc.limit,
            },
        ) from exc
    return job
