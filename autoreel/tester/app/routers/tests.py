"""Test endpoints: run the gate for a job and read its latest report."""

from __future__ import annotations

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import TesterSettings
from app.db import get_db
from app.deps import get_storage, get_tester_settings
from app.runner import HandoffNotFound, JobNotFound, run_test_job
from app.schemas import TestQueuedOut, TestReportOut, TestRunOut
from shared.db.models import Job, TestReportRecord
from shared.schemas import TestCheck
from shared.storage import HandoffStorage

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/tests", tags=["tests"])

TASK_NAME = "tester.tasks.run_tests"


@router.post(
    "/{job_id}/run",
    response_model=TestRunOut,
    responses={202: {"model": TestQueuedOut}},
)
def run_tests(
    job_id: UUID,
    sync: bool = Query(
        default=False,
        description="Run inline instead of enqueueing on the tester Celery queue.",
    ),
    db: Session = Depends(get_db),
    storage: HandoffStorage = Depends(get_storage),
    settings: TesterSettings = Depends(get_tester_settings),
):
    """Run all eight checks for a job (``?sync=true``) or enqueue them."""
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    if not sync:
        from app.tasks import run_tests as run_tests_task

        try:
            run_tests_task.delay(str(job_id))
        except Exception as exc:
            logger.warning(
                "test_task_dispatch_failed",
                extra={"job_id": str(job_id), "error": str(exc)},
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Task queue unavailable; retry with ?sync=true",
            ) from exc
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content=TestQueuedOut(job_id=job_id).model_dump(mode="json"),
        )

    try:
        result = run_test_job(
            db, storage, job_id, settings=settings, actor="tester-api"
        )
    except JobNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Job not found"
        ) from exc
    except HandoffNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Creator handoff not found (ready_test manifest missing)",
        ) from exc

    return TestRunOut(
        job_id=result.job_id,
        overall=result.report.overall,
        checks=result.report.checks,
        fix_instructions=result.report.fix_instructions,
        disclaimer=result.report.disclaimer,
        decision=result.decision.outcome,
        job_status=result.decision.job_status,
        review_required=result.decision.outcome == "needs_review",
        ready_manifest_key=result.decision.ready_manifest_key,
    )


@router.get("/{job_id}/report", response_model=TestReportOut)
def get_report(job_id: UUID, db: Session = Depends(get_db)) -> TestReportOut:
    """Latest persisted report for a job."""
    record = db.scalar(
        select(TestReportRecord)
        .where(TestReportRecord.job_id == job_id)
        .order_by(TestReportRecord.created_at.desc())
    )
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="No test report for this job"
        )
    return TestReportOut(
        job_id=job_id,
        checks=[TestCheck.model_validate(check) for check in record.checks],
        overall=record.overall,
        fix_instructions=record.fix_instructions,
    )
