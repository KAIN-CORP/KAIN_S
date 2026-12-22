"""Celery tasks for the Creator pipeline.

Every task has an explicit, globally unique name prefixed with the service
(``creator.tasks.*``) -- never the default ``app.tasks.*`` -- so multiple agent
workers can share one broker. The queue is ``creator``.

Stage tasks are individually retryable: each one re-enters the pipeline at its
own stage using the artifacts already in the job work directory.
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from sqlalchemy import select

from shared.config import get_settings
from shared.db.models import Job
from shared.state_machine import JobState
from shared.storage import HandoffStorage, build_storage

from app.config import CreatorSettings, get_creator_settings
from app.db import SessionLocal
from app.pipeline.errors import CreatorStageError
from app.pipeline.models import Stage
from app.pipeline.remediation import remediate_job as run_remediation
from app.pipeline.service import produce_job as run_production
from app.pipeline.service import run_single_stage
from app.repository import load_job
from app.worker import celery

logger = logging.getLogger("creator.tasks")

#: Shared retry policy: only expected stage failures retry, with backoff.
_RETRY: dict[str, Any] = {
    "bind": True,
    "autoretry_for": (CreatorStageError,),
    "retry_backoff": True,
    "retry_jitter": True,
    "max_retries": get_creator_settings().max_stage_retries,
}


def _deps() -> tuple[HandoffStorage, CreatorSettings]:
    return build_storage(get_settings()), get_creator_settings()


def _run_stage(job_id: str, stage: Stage) -> dict[str, Any]:
    storage, settings = _deps()
    with SessionLocal() as db:
        result = run_single_stage(
            db, UUID(job_id), stage, storage=storage, settings=settings
        )
        return result.as_dict()


@celery.task(name="creator.tasks.produce_job", **_RETRY)
def produce_job(self, job_id: str) -> dict[str, Any]:
    """Full production run for one job (or remediation when rejected)."""
    storage, settings = _deps()
    with SessionLocal() as db:
        result = run_production(db, UUID(job_id), storage=storage, settings=settings)
        return result.as_dict()


@celery.task(name="creator.tasks.remediate_job", **_RETRY)
def remediate_job(self, job_id: str) -> dict[str, Any]:
    """Regenerate only the failing parts of a rejected job."""
    storage, settings = _deps()
    with SessionLocal() as db:
        job = load_job(db, UUID(job_id))
        result = run_remediation(db, job, storage=storage, settings=settings)
        return result.as_dict()


@celery.task(name="creator.tasks.produce_tick")
def produce_tick(limit: int = 5) -> dict[str, Any]:
    """Periodic dispatch: enqueue production for BRIEFED jobs."""
    with SessionLocal() as db:
        job_ids = [
            str(job.id)
            for job in db.scalars(
                select(Job)
                .where(Job.status == JobState.BRIEFED)
                .order_by(Job.created_at)
                .limit(limit)
            )
        ]
    for job_id in job_ids:
        produce_job.delay(job_id)
    logger.info("produce_tick", extra={"dispatched": len(job_ids)})
    return {"dispatched": job_ids}


@celery.task(name="creator.tasks.script", **_RETRY)
def script_stage(self, job_id: str) -> dict[str, Any]:
    return _run_stage(job_id, Stage.SCRIPT)


@celery.task(name="creator.tasks.voice", **_RETRY)
def voice_stage(self, job_id: str) -> dict[str, Any]:
    return _run_stage(job_id, Stage.VOICE)


@celery.task(name="creator.tasks.visuals", **_RETRY)
def visuals_stage(self, job_id: str) -> dict[str, Any]:
    return _run_stage(job_id, Stage.VISUALS)


@celery.task(name="creator.tasks.captions", **_RETRY)
def captions_stage(self, job_id: str) -> dict[str, Any]:
    return _run_stage(job_id, Stage.CAPTIONS)


@celery.task(name="creator.tasks.assemble", **_RETRY)
def assemble_stage(self, job_id: str) -> dict[str, Any]:
    return _run_stage(job_id, Stage.ASSEMBLE)


@celery.task(name="creator.tasks.metadata", **_RETRY)
def metadata_stage(self, job_id: str) -> dict[str, Any]:
    return _run_stage(job_id, Stage.METADATA)


@celery.task(name="creator.tasks.handoff", **_RETRY)
def handoff_stage(self, job_id: str) -> dict[str, Any]:
    return _run_stage(job_id, Stage.HANDOFF)
