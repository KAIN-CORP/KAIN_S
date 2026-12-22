"""High-level production entry points shared by the API and Celery tasks."""

from __future__ import annotations

import logging
from uuid import UUID

from sqlalchemy.orm import Session

from shared.db.models import Job
from shared.handoff import READY_TEST, job_key
from shared.state_machine import InvalidTransition, JobState
from shared.storage import HandoffStorage

from app.channel import ChannelSettings
from app.config import CreatorSettings
from app.pipeline.assemble import Assembler
from app.pipeline.captions import Captioner
from app.pipeline.models import ProductionResult, Stage
from app.pipeline.production import Production
from app.pipeline.remediation import remediate_job
from app.providers import ProviderSet
from app.repository import (
    JobNotFoundError,
    latest_video,
    load_brief,
    load_channel,
    transition_job,
)

logger = logging.getLogger("creator.pipeline.service")


def _existing_result(db: Session, job: Job) -> ProductionResult:
    video = latest_video(db, job.id)
    return ProductionResult(
        job_id=job.id,
        status=JobState(job.status),
        created=False,
        manifest_key=job_key(READY_TEST, job.id, "manifest.json"),
        video_id=video.id if video is not None else None,
        noop=True,
    )


def produce_job(
    db: Session,
    job_id: UUID,
    *,
    storage: HandoffStorage,
    settings: CreatorSettings,
    providers: ProviderSet | None = None,
    assembler: Assembler | None = None,
    captioner: Captioner | None = None,
) -> ProductionResult:
    """Produce (or remediate) one job.

    Idempotent: an already CREATED job returns its existing result. A REJECTED
    job is routed through remediation. A BRIEFED job is moved to CREATING with
    an audit row before the pipeline starts.
    """
    job = db.get(Job, job_id)
    if job is None:
        raise JobNotFoundError(str(job_id))

    state = JobState(job.status)
    if state is JobState.CREATED:
        return _existing_result(db, job)
    if state is JobState.REJECTED:
        return remediate_job(
            db,
            job,
            storage=storage,
            settings=settings,
            providers=providers,
            assembler=assembler,
            captioner=captioner,
        )
    if state is JobState.BRIEFED:
        transition_job(
            db,
            job,
            JobState.CREATING,
            actor="creator",
            reason="creator started production",
        )
    elif state is not JobState.CREATING:
        raise InvalidTransition(state, JobState.CREATING)

    brief = load_brief(storage, job)
    channel: ChannelSettings = load_channel(db, job.channel_id)
    production = Production(
        db=db,
        job=job,
        brief=brief,
        channel=channel,
        storage=storage,
        settings=settings,
        providers=providers,
        assembler=assembler,
        captioner=captioner,
    )
    try:
        return production.run()
    except Exception as exc:
        # Do not persist partial stage output: roll back, then record the error.
        db.rollback()
        stored = db.get(Job, job_id)
        if stored is not None:
            stored.last_error = f"{type(exc).__name__}: {exc}"[:2000]
            db.commit()
        raise


def run_single_stage(
    db: Session,
    job_id: UUID,
    stage: Stage,
    *,
    storage: HandoffStorage,
    settings: CreatorSettings,
    providers: ProviderSet | None = None,
    assembler: Assembler | None = None,
    captioner: Captioner | None = None,
) -> ProductionResult:
    """Re-run one pipeline stage for a job that is already in production."""
    job = db.get(Job, job_id)
    if job is None:
        raise JobNotFoundError(str(job_id))

    state = JobState(job.status)
    if state is JobState.CREATED:
        return _existing_result(db, job)
    if state is not JobState.CREATING:
        raise InvalidTransition(state, JobState.CREATING)

    brief = load_brief(storage, job)
    channel: ChannelSettings = load_channel(db, job.channel_id)
    production = Production(
        db=db,
        job=job,
        brief=brief,
        channel=channel,
        storage=storage,
        settings=settings,
        providers=providers,
        assembler=assembler,
        captioner=captioner,
    )
    production.run_stage(stage, reason="task")
    return production.result()
