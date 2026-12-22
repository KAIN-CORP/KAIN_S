"""Maintenance services: stuck jobs and budget alerts (no broker needed)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.services.maintenance import check_budgets, sweep_stuck_jobs
from shared.config import Settings
from shared.costs import log_cost
from shared.db.base import utcnow
from shared.db.models import (
    AlertEvent,
    BudgetLimit,
    BudgetScope,
    Channel,
    Job,
    ReviewQueueItem,
)
from shared.state_machine import JobState


def test_stuck_job_is_alerted_and_queued_once(db: Session, channel: Channel) -> None:
    job = Job(
        channel_id=channel.id, status=JobState.CREATING, idempotency_key="stuck-job"
    )
    db.add(job)
    db.commit()
    job.updated_at = utcnow() - timedelta(hours=3)
    db.commit()

    now = utcnow()
    assert sweep_stuck_jobs(db, Settings(), now=now) == 1
    db.commit()
    assert db.scalar(select(func.count()).select_from(AlertEvent)) == 1
    assert db.scalar(select(func.count()).select_from(ReviewQueueItem)) == 1

    # Re-running must not duplicate the alert or the review item.
    assert sweep_stuck_jobs(db, Settings(), now=now) == 1
    db.commit()
    assert db.scalar(select(func.count()).select_from(AlertEvent)) == 1
    assert db.scalar(select(func.count()).select_from(ReviewQueueItem)) == 1


def test_fresh_job_is_not_flagged(db: Session, channel: Channel) -> None:
    db.add(Job(channel_id=channel.id, status=JobState.CREATING, idempotency_key="fresh"))
    db.commit()
    assert sweep_stuck_jobs(db, Settings()) == 0


def test_future_scheduled_job_is_not_flagged(db: Session, channel: Channel) -> None:
    job = Job(
        channel_id=channel.id,
        status=JobState.SCHEDULED,
        idempotency_key="future-scheduled",
        scheduled_for=utcnow() + timedelta(days=1),
    )
    db.add(job)
    db.commit()
    job.updated_at = utcnow() - timedelta(days=2)
    db.commit()

    assert sweep_stuck_jobs(db, Settings(), now=utcnow()) == 0


def test_budget_alerts_are_deduplicated_per_level(db: Session) -> None:
    db.add(
        BudgetLimit(
            scope_type=BudgetScope.GLOBAL, scope_id="global", daily_limit=Decimal("10")
        )
    )
    log_cost(db, agent="creator", provider="mock", amount="8.5")
    db.commit()

    assert check_budgets(db, Settings()) == 1
    db.commit()
    assert check_budgets(db, Settings()) == 0  # same level, same day

    log_cost(db, agent="creator", provider="mock", amount="2")
    db.commit()
    assert check_budgets(db, Settings()) == 1
    db.commit()

    codes = sorted(db.scalars(select(AlertEvent.code)))
    assert codes == ["budget.exceeded", "budget.warning"]
