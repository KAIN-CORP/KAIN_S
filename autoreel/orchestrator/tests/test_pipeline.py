"""Scheduler planning and application tests (no broker involved)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.services.pipeline import PipelineAction, apply_actions, plan_actions
from shared.costs import log_cost
from shared.db.models import BudgetLimit, BudgetScope, Channel, Job
from shared.state_machine import JobState

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)


@pytest.fixture()
def job_factory(db: Session, channel: Channel):
    def make(state: JobState, scheduled_for: datetime | None = None) -> Job:
        job = Job(
            channel_id=channel.id,
            status=state,
            idempotency_key=str(uuid4()),
            scheduled_for=scheduled_for,
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        return job

    return make


def actions_for(actions: list[PipelineAction], job_id) -> PipelineAction | None:
    return next((action for action in actions if action.job_id == job_id), None)


def test_plan_dispatches_briefed_and_created(db: Session, job_factory) -> None:
    briefed = job_factory(JobState.BRIEFED)
    created = job_factory(JobState.CREATED)

    actions = plan_actions(db, now=NOW)

    creator = actions_for(actions, briefed.id)
    assert creator is not None
    assert creator.to_state is JobState.CREATING
    assert creator.task_name == "creator.tasks.produce_job"
    assert creator.queue == "creator"

    tester = actions_for(actions, created.id)
    assert tester is not None
    assert tester.to_state is JobState.TESTING
    assert tester.task_name == "tester.tasks.run_tests"


def test_plan_respects_schedule_and_channel_pause(db: Session, job_factory, channel: Channel) -> None:
    future = job_factory(JobState.APPROVED, scheduled_for=NOW + timedelta(hours=2))
    approved_due = job_factory(JobState.APPROVED, scheduled_for=NOW - timedelta(minutes=1))
    scheduled_due = job_factory(JobState.SCHEDULED, scheduled_for=NOW - timedelta(minutes=1))

    paused_channel = Channel(name="Paused Channel", niche="paused", is_active=False)
    db.add(paused_channel)
    db.commit()
    paused_job = Job(
        channel_id=paused_channel.id,
        status=JobState.BRIEFED,
        idempotency_key=str(uuid4()),
    )
    db.add(paused_job)
    db.commit()
    db.refresh(paused_job)

    actions = plan_actions(db, now=NOW)

    assert actions_for(actions, future.id) is None

    approved = actions_for(actions, approved_due.id)
    assert approved is not None
    assert approved.to_state is JobState.SCHEDULED
    assert approved.task_name is None

    # The Publisher owns SCHEDULED -> PUBLISHING after reading the manifest's
    # own schedule; the orchestrator must not pre-transition it.
    assert actions_for(actions, scheduled_due.id) is None

    assert actions_for(actions, paused_job.id) is None


def test_rejected_job_is_dispatched_for_remediation(db: Session, job_factory) -> None:
    job = job_factory(JobState.REJECTED)
    job.retry_count = 1
    db.commit()

    action = actions_for(plan_actions(db, now=NOW), job.id)

    assert action is not None
    assert action.to_state is JobState.CREATING
    assert action.task_name == "creator.tasks.remediate_job"
    assert action.queue == "creator"


def test_retry_exhausted_rejection_waits_for_a_human(db: Session, job_factory) -> None:
    job = job_factory(JobState.REJECTED)
    job.retry_count = 3
    db.commit()

    assert actions_for(plan_actions(db, now=NOW), job.id) is None


def test_apply_rejection_moves_to_creator(db: Session, job_factory) -> None:
    job = job_factory(JobState.REJECTED)
    job.retry_count = 1
    db.commit()
    dispatched: list[PipelineAction] = []

    applied = apply_actions(db, plan_actions(db, now=NOW), dispatched.append)

    assert applied == 1
    assert dispatched[0].task_name == "creator.tasks.remediate_job"
    db.refresh(job)
    assert job.status is JobState.CREATING


def test_approved_job_without_schedule_is_scheduled(db: Session, job_factory) -> None:
    job = job_factory(JobState.APPROVED)
    actions = plan_actions(db, now=NOW)
    action = actions_for(actions, job.id)
    assert action is not None
    assert action.to_state is JobState.SCHEDULED
    assert action.task_name is None


def test_apply_transitions_and_dispatches(db: Session, job_factory) -> None:
    job = job_factory(JobState.BRIEFED)
    dispatched: list[PipelineAction] = []

    applied = apply_actions(db, plan_actions(db, now=NOW), dispatched.append)

    assert applied == 1
    assert len(dispatched) == 1
    assert dispatched[0].task_name == "creator.tasks.produce_job"
    db.refresh(job)
    assert job.status is JobState.CREATING


def test_apply_skips_when_budget_exceeded(db: Session, job_factory) -> None:
    job = job_factory(JobState.BRIEFED)
    db.add(
        BudgetLimit(
            scope_type=BudgetScope.AGENT, scope_id="creator", daily_limit=Decimal("0.01")
        )
    )
    db.commit()
    log_cost(db, agent="creator", provider="mock", amount="1")
    db.commit()
    dispatched: list[PipelineAction] = []

    applied = apply_actions(db, plan_actions(db, now=NOW), dispatched.append)

    assert applied == 0
    assert dispatched == []
    db.refresh(job)
    assert job.status is JobState.BRIEFED


def test_apply_records_dispatch_failure(db: Session, job_factory) -> None:
    job = job_factory(JobState.BRIEFED)

    def broken_dispatch(action: PipelineAction) -> None:
        raise ConnectionError("broker down")

    applied = apply_actions(db, plan_actions(db, now=NOW), broken_dispatch)

    assert applied == 1
    db.refresh(job)
    assert job.status is JobState.CREATING
    assert "broker down" in (job.last_error or "")
