"""Celery tasks.

Task names are globally unique and service-prefixed: never rely on the default
``app.tasks.*`` name, because several services share the same Python package
name ``app`` in different deployments.
"""

from __future__ import annotations

import logging
from uuid import UUID

from app.db import SessionLocal
from app.runner import run_test_job
from app.worker import celery
from shared.config import get_settings
from shared.storage import build_storage

logger = logging.getLogger(__name__)


@celery.task(name="tester.tasks.run_tests")
def run_tests(job_id: str) -> dict:
    """Run the QA gate for one job and return a small JSON summary."""
    job_uuid = UUID(job_id)
    logger.info("test_task_started", extra={"job_id": str(job_uuid), "task": "tester.tasks.run_tests"})
    storage = build_storage(get_settings())
    session = SessionLocal()
    try:
        result = run_test_job(session, storage, job_uuid, actor="tester-worker")
        summary = {
            "job_id": str(job_uuid),
            "overall": result.report.overall.value,
            "decision": result.decision.outcome,
            "job_status": result.decision.job_status.value,
        }
        logger.info("test_task_finished", extra=summary)
        return summary
    finally:
        session.close()
