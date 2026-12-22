"""Periodic maintenance: stuck-job detection and budget threshold alerts.

Extracted from the Celery tasks so the logic is testable without a broker.
Callers own the transaction.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.services.alerts import notify
from app.services.budgets import evaluate_limit
from shared.config import Settings
from shared.db.base import utcnow
from shared.db.models import (
    AlertSeverity,
    BudgetLimit,
    Job,
    ReviewQueueItem,
    ReviewStatus,
)
from shared.state_machine import JobState

logger = logging.getLogger("orchestrator.maintenance")

#: How long a job may sit in a state before it is flagged as stuck.
STUCK_AFTER: dict[JobState, timedelta] = {
    JobState.CREATING: timedelta(hours=2),
    JobState.CREATED: timedelta(hours=1),
    JobState.TESTING: timedelta(hours=1),
    JobState.REJECTED: timedelta(hours=6),
    JobState.APPROVED: timedelta(days=1),
    JobState.SCHEDULED: timedelta(hours=6),
    JobState.PUBLISHING: timedelta(minutes=30),
    JobState.NEEDS_REVIEW: timedelta(days=7),
}


def _aware(value: datetime) -> datetime:
    """SQLite drops timezone info; treat naive timestamps as UTC."""
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def sweep_stuck_jobs(
    db: Session, settings: Settings, *, now: datetime | None = None
) -> int:
    """Alert on and queue-review jobs that stopped moving. Returns the count."""
    now = now or utcnow()
    flagged = 0
    jobs = db.scalars(
        select(Job).where(
            Job.status.notin_(
                [JobState.FAILED, JobState.CANCELLED, JobState.PUBLISHED, JobState.TRACKING]
            )
        )
    )
    for job in jobs:
        state = JobState(job.status)
        threshold = STUCK_AFTER.get(state)
        if threshold is None:
            continue
        # Waiting for a future publish time is not "stuck".
        if state in {JobState.APPROVED, JobState.SCHEDULED} and job.scheduled_for:
            if _aware(job.scheduled_for) > now:
                continue
        since = _aware(job.updated_at)
        if now - since < threshold:
            continue
        flagged += 1
        notify(
            db,
            settings,
            code="job.stuck",
            severity=AlertSeverity.CRITICAL,
            message=f"Job {job.id} stuck in {job.status} since {since.isoformat()}",
            dedupe_key=f"stuck:{job.id}:{job.status.value}",
            details={"job_id": str(job.id), "state": job.status.value},
        )
        if db.scalar(select(ReviewQueueItem).where(ReviewQueueItem.job_id == job.id)) is None:
            db.add(
                ReviewQueueItem(
                    job_id=job.id,
                    reason=f"Stuck in {job.status} since {since.isoformat()}",
                    status=ReviewStatus.PENDING,
                )
            )
    return flagged


def check_budgets(
    db: Session, settings: Settings, *, now: datetime | None = None
) -> int:
    """Raise one deduplicated alert per scope/day/level. Returns alerts created."""
    raised = 0
    today = (now or utcnow()).date().isoformat()
    limits = db.scalars(select(BudgetLimit).where(BudgetLimit.is_active.is_(True)))
    for limit in limits:
        status = evaluate_limit(db, limit, now=now)
        if status.level not in {"warning", "exceeded"}:
            continue
        event = notify(
            db,
            settings,
            code=f"budget.{status.level}",
            severity=AlertSeverity.WARNING
            if status.level == "warning"
            else AlertSeverity.CRITICAL,
            message=(
                f"Budget {status.level} for {status.scope_type}:{status.scope_id} "
                f"-- ${status.spent} of ${status.limit} ({status.ratio:.0%})"
            ),
            dedupe_key=f"budget:{status.scope_type}:{status.scope_id}:{today}:{status.level}",
            details={
                "scope_type": status.scope_type,
                "scope_id": status.scope_id,
                "spent": str(status.spent),
                "limit": str(status.limit),
            },
        )
        if event is not None:
            raised += 1
    return raised
