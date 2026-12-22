"""Rejection remediation: regenerate only failing parts, then resubmit."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest
from shared.db.models import AuditLog
from shared.handoff import REJECTED, job_key, write_model
from shared.schemas import TestCheck as ReportCheck, TestReport
from shared.schemas.common import CheckName, Verdict
from shared.state_machine import JobState, RetryLimitExceeded
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.pipeline.files import read_stage_log
from app.pipeline.models import STAGE_ORDER, Stage
from app.pipeline.remediation import build_remediation_plan, remediate_job
from app.pipeline.service import produce_job


def _report(job_id, checks: list[CheckName], fix: str = "Fix it") -> TestReport:
    now = datetime.now(timezone.utc)
    return TestReport(
        job_id=job_id,
        checks=[
            ReportCheck(
                name=name,
                verdict=Verdict.FAIL,
                reasons=[f"{name.value} failed"],
                timestamps=[now],
            )
            for name in checks
        ],
        overall=Verdict.FAIL,
        fix_instructions=[fix],
    )


def write_rejection(storage, job, checks: list[CheckName], fix_text: str) -> TestReport:
    report = _report(job.id, checks, fix_text)
    write_model(storage, job_key(REJECTED, job.id, "test_report.json"), report)
    storage.write_bytes(
        job_key(REJECTED, job.id, "fix_instructions.txt"), fix_text.encode("utf-8")
    )
    return report


@pytest.mark.parametrize(
    ("check", "expected"),
    [
        (CheckName.TECHNICAL, (Stage.ASSEMBLE, Stage.HANDOFF)),
        (CheckName.METADATA, (Stage.METADATA, Stage.HANDOFF)),
        (CheckName.FACTUAL, STAGE_ORDER),
    ],
)
def test_remediation_plan_maps_checks(check: CheckName, expected) -> None:
    plan = build_remediation_plan(_report(uuid4(), [check]), "please fix")
    assert plan.stages == expected


def test_metadata_rejection_regenerates_only_metadata_and_handoff(
    production_factory,
    job,
    brief,
    db: Session,
    storage,
    creator_settings,
) -> None:
    production = production_factory(job, brief)
    production.run()
    before = read_stage_log(production.work_dir)

    job.status = JobState.REJECTED
    job.retry_count = 1
    db.commit()
    write_rejection(storage, job, [CheckName.METADATA], "The title is too long")

    result = produce_job(db, job.id, storage=storage, settings=creator_settings)

    db.refresh(job)
    assert job.status == JobState.CREATED
    assert result.status == JobState.CREATED

    after = read_stage_log(production.work_dir)
    regenerated = [entry["stage"] for entry in after[len(before):]]
    assert regenerated == ["metadata", "handoff"]

    transitions = [
        (row.details["from_state"], row.details["to_state"])
        for row in db.scalars(
            select(AuditLog)
            .where(AuditLog.entity_id == str(job.id), AuditLog.action == "job.transition")
            .order_by(AuditLog.created_at)
        )
    ]
    assert transitions.count(("CREATING", "CREATED")) == 2
    assert transitions.count(("REJECTED", "CREATING")) == 1


def test_remediation_is_idempotent_for_the_same_report(
    production_factory,
    job,
    brief,
    db: Session,
    storage,
    creator_settings,
) -> None:
    production = production_factory(job, brief)
    production.run()
    job.status = JobState.REJECTED
    job.retry_count = 1
    db.commit()
    write_rejection(storage, job, [CheckName.METADATA], "Shorten the title")

    produce_job(db, job.id, storage=storage, settings=creator_settings)
    log_length = len(read_stage_log(production.work_dir))

    again = remediate_job(db, job, storage=storage, settings=creator_settings)
    assert again.noop is True
    assert len(read_stage_log(production.work_dir)) == log_length


def test_remediation_respects_retry_budget(
    job,
    brief,
    db: Session,
    storage,
    creator_settings,
) -> None:
    job.status = JobState.REJECTED
    job.retry_count = 3
    db.commit()
    write_rejection(storage, job, [CheckName.TECHNICAL], "Video is broken")

    with pytest.raises(RetryLimitExceeded):
        produce_job(db, job.id, storage=storage, settings=creator_settings)


def test_missing_rejection_report_is_actionable_error(
    job, db: Session, storage, creator_settings
) -> None:
    from app.pipeline.errors import RemediationError

    job.status = JobState.REJECTED
    db.commit()
    with pytest.raises(RemediationError):
        produce_job(db, job.id, storage=storage, settings=creator_settings)
