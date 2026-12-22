"""Publisher HTTP API.

| Method | Path                              | Purpose                                  |
| ------ | --------------------------------- | ---------------------------------------- |
| POST   | /api/v1/publish/{job_id}           | publish now (``?dry_run=true``, ``?sync=true``) |
| GET    | /api/v1/publish/logs              | recent publish log entries               |
| GET    | /healthz                         | liveness (from shared.runtime)           |

Without ``sync=true`` the request is queued on the ``publisher`` Celery queue.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from shared.config import get_settings
from shared.db.models import Job, PublishLog
from shared.storage import HandoffStorage, build_storage

from app.config import PublisherSettings, get_publisher_settings
from app.db import get_db
from app.runtime import PublisherRuntime, build_runtime
from app.schemas import PublishLogEntry, PublishRunResponse
from app.service import (
    JobNotFound,
    ManifestInvalid,
    ManifestNotFound,
    publish_job,
)
from app.tasks import publish_job_task

router = APIRouter(prefix="/api/v1/publish", tags=["publish"])


def get_storage() -> HandoffStorage:
    """Handoff storage dependency (overridden in tests)."""
    return build_storage(get_settings())


def get_runtime() -> PublisherRuntime:
    """Driver/vision/alerter dependency (overridden in tests)."""
    return build_runtime()


def get_config() -> PublisherSettings:
    """Publisher settings dependency (overridden in tests)."""
    return get_publisher_settings()


@router.post("/{job_id}", response_model=PublishRunResponse)
def publish(
    job_id: UUID,
    dry_run: bool = Query(default=False),
    sync: bool = Query(default=False),
    db: Session = Depends(get_db),
    storage: HandoffStorage = Depends(get_storage),
    runtime: PublisherRuntime = Depends(get_runtime),
    config: PublisherSettings = Depends(get_config),
) -> PublishRunResponse:
    """Run a publish synchronously or enqueue it on the publisher queue."""
    if db.get(Job, job_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    # Live mode off -> always rehearse, even if the caller asked for a real run.
    effective_dry_run = dry_run or not config.live_mode

    if not sync:
        task = publish_job_task.delay(str(job_id), dry_run=effective_dry_run)
        return PublishRunResponse(job_id=job_id, status="queued", task_id=task.id)

    try:
        outcome = publish_job(
            db,
            storage,
            job_id,
            dry_run=effective_dry_run,
            runtime=runtime,
            settings=config,
        )
    except JobNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found") from exc
    except ManifestNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ManifestInvalid as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    return PublishRunResponse(**outcome.as_dict())


@router.get("/logs", response_model=list[PublishLogEntry])
def list_logs(
    job_id: UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[PublishLog]:
    """Recent publish attempts, newest first (never contains profile data)."""
    stmt = select(PublishLog).order_by(PublishLog.created_at.desc()).limit(limit)
    if job_id is not None:
        stmt = stmt.where(PublishLog.job_id == job_id)
    return list(db.scalars(stmt))
