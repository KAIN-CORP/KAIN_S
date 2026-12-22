"""Scheduler planning: which jobs to dispatch to which agent next."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.services.budgets import BudgetExceeded, enforce_budget
from app.services.jobs import transition_job
from shared.db.base import utcnow
from shared.db.models import Channel, Job
from shared.state_machine import (
    MAX_TEST_RETRIES,
    InvalidTransition,
    JobState,
    RetryLimitExceeded,
)

logger = logging.getLogger("orchestrator.scheduler")


@dataclass(frozen=True, slots=True)
class PipelineAction:
    job_id: UUID
    channel_id: UUID
    from_state: JobState
    to_state: JobState
    agent: str
    task_name: str | None = None
    queue: str | None = None


#: state -> (next state, agent, task, queue).
#:
#: SCHEDULED is deliberately absent: the Publisher's tick owns
#: SCHEDULED -> PUBLISHING after checking the manifest's own schedule. If the
#: scheduler pre-transitioned, the Publisher would see PUBLISHING and refuse as
#: "crashed mid-publish" -- a job that can never publish.
#:
#: APPROVED has no task: it only becomes SCHEDULED, and the Publisher's tick
#: picks up due manifests from there.
_DISPATCH: dict[JobState, tuple[JobState, str, str | None, str | None]] = {
    JobState.BRIEFED: (JobState.CREATING, "creator", "creator.tasks.produce_job", "creator"),
    JobState.CREATED: (JobState.TESTING, "tester", "tester.tasks.run_tests", "tester"),
    JobState.REJECTED: (
        JobState.CREATING,
        "creator",
        "creator.tasks.remediate_job",
        "creator",
    ),
    JobState.APPROVED: (JobState.SCHEDULED, "publisher", None, None),
}


def _aware(value: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; treat them as UTC."""
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def plan_actions(db: Session, *, now: datetime | None = None) -> list[PipelineAction]:
    """Compute dispatchable state changes without applying them."""
    now = now or utcnow()
    actions: list[PipelineAction] = []
    jobs = db.scalars(
        select(Job)
        .where(Job.status.in_(list(_DISPATCH)))
        .order_by(Job.created_at)
    )
    for job in jobs:
        channel = db.get(Channel, job.channel_id)
        if channel is None or not channel.is_active:
            continue
        state = JobState(job.status)
        # A rejected job beyond the Creator retry budget must stay for a human.
        if state is JobState.REJECTED and job.retry_count > MAX_TEST_RETRIES:
            continue
        scheduled_for = _aware(job.scheduled_for)
        if state is JobState.APPROVED and scheduled_for and scheduled_for > now:
            continue
        to_state, agent, task_name, queue = _DISPATCH[state]
        actions.append(
            PipelineAction(
                job_id=job.id,
                channel_id=job.channel_id,
                from_state=JobState(job.status),
                to_state=to_state,
                agent=agent,
                task_name=task_name,
                queue=queue,
            )
        )
    return actions


def apply_actions(
    db: Session,
    actions: list[PipelineAction],
    dispatch: Callable[[PipelineAction], None],
) -> int:
    """Apply planned transitions (budget-checked) and dispatch their tasks.

    Returns the number of applied actions. A dispatch failure is recorded on the
    job and left for the stuck-job sweeper -- the state is never rolled back,
    because re-dispatching a possibly-started task is worse than a stuck job.
    """
    applied = 0
    for action in actions:
        # Lock the row so two orchestrator workers cannot both dispatch it.
        job = db.scalar(select(Job).where(Job.id == action.job_id).with_for_update())
        if job is None or JobState(job.status) is not action.from_state:
            continue
        try:
            enforce_budget(db, agent=action.agent, channel_id=action.channel_id)
        except BudgetExceeded:
            logger.warning(
                "scheduler.budget_blocked",
                extra={"job_id": str(action.job_id), "agent": action.agent},
            )
            continue

        if action.from_state is JobState.APPROVED and job.scheduled_for is None:
            job.scheduled_for = utcnow()
        try:
            transition_job(
                db,
                job,
                action.to_state,
                actor="orchestrator:scheduler",
                reason=f"dispatch {action.task_name or 'schedule'}",
            )
        except (InvalidTransition, RetryLimitExceeded) as exc:
            db.rollback()
            logger.warning(
                "scheduler.transition_blocked",
                extra={"job_id": str(action.job_id), "error": type(exc).__name__},
            )
            continue
        if action.task_name:
            try:
                dispatch(action)
            except Exception as exc:  # noqa: BLE001 - record and keep the pipeline moving
                job.last_error = f"dispatch failed: {exc}"
                db.commit()
                logger.error(
                    "scheduler.dispatch_failed",
                    extra={"job_id": str(action.job_id), "task": action.task_name},
                )
        applied += 1
    return applied
