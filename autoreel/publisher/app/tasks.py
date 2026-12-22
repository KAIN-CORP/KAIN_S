"""Celery tasks.

Task names are globally unique and namespaced by service:

* ``publisher.tasks.publish_job`` -- publish one job (``job_id``, ``dry_run``).
* ``publisher.tasks.publish_tick`` -- periodic scan of ``ready/`` for due,
  approved manifests; dispatches ``publish_job`` for each.

Both run on the ``publisher`` queue (see ``app/worker.py``).
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from uuid import UUID

from shared.config import get_settings
from shared.storage import build_storage

from app.config import get_publisher_settings
from app.db import SessionLocal
from app.runtime import build_runtime
from app.service import PublishOutcomeStatus, find_due_jobs, publish_job
from app.worker import celery

logger = logging.getLogger(__name__)


@celery.task(bind=True, name="publisher.tasks.publish_job", max_retries=3)
def publish_job_task(self, job_id: str, dry_run: bool = False) -> dict:
    """Publish one job. Deferrals (cap/gap) retry later; everything else returns."""
    settings = get_publisher_settings()
    effective_dry_run = dry_run or not settings.live_mode
    storage = build_storage(get_settings())
    runtime = build_runtime(settings)
    with SessionLocal() as db:
        outcome = publish_job(
            db,
            storage,
            UUID(job_id),
            dry_run=effective_dry_run,
            runtime=runtime,
            settings=settings,
        )
    logger.info(
        "publisher_task_finished",
        extra={
            "job_id": job_id,
            "status": outcome.status.value,
            "dry_run": effective_dry_run,
        },
    )
    if outcome.status is PublishOutcomeStatus.DEFERRED and not effective_dry_run:
        raise self.retry(countdown=settings.defer_retry_seconds)
    return outcome.as_dict()


@celery.task(name="publisher.tasks.publish_tick")
def publish_tick() -> dict:
    """Find approved manifests whose scheduled time passed and enqueue them."""
    settings = get_publisher_settings()
    if not settings.live_mode:
        logger.info("publisher_tick_skipped", extra={"reason": "live_mode_disabled"})
        return {"dispatched": [], "skipped": "live_mode_disabled"}
    storage = build_storage(get_settings())
    with SessionLocal() as db:
        job_ids = find_due_jobs(
            db,
            storage,
            now=datetime.now(timezone.utc),
            limit=settings.tick_batch_limit,
        )
    dispatched: list[str] = []
    for job_id in job_ids:
        publish_job_task.delay(str(job_id))
        dispatched.append(str(job_id))
    if dispatched:
        logger.info("publisher_tick_dispatched", extra={"job_ids": dispatched})
    return {"dispatched": dispatched}
