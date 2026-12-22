"""Video production endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from shared.db.models import Job
from shared.state_machine import InvalidTransition, RetryLimitExceeded
from shared.storage import HandoffStorage

from app.config import CreatorSettings
from app.db import get_db
from app.deps import get_creator_config, get_handoff_storage
from app.pipeline.errors import CreatorStageError, RemediationError
from app.pipeline.service import produce_job as run_production
from app.repository import (
    BriefMissingError,
    ChannelMissingError,
    JobNotFoundError,
    latest_video,
)
from app.schemas import ProduceResponse, VideoDetail, job_summary, video_summary

router = APIRouter(prefix="/api/v1/videos", tags=["videos"])


def _conflict(code: str, message: str, **extra: object) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={"code": code, "message": message, **extra},
    )


@router.post("/{job_id}/produce", response_model=ProduceResponse)
def produce(
    job_id: UUID,
    response: Response,
    sync: bool = Query(default=False, description="Run inline instead of queueing Celery"),
    db: Session = Depends(get_db),
    storage: HandoffStorage = Depends(get_handoff_storage),
    settings: CreatorSettings = Depends(get_creator_config),
) -> ProduceResponse:
    """Start production for a job (queued by default, inline with ``?sync=true``)."""
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    if not sync:
        from app.tasks import produce_job as produce_task

        task = produce_task.delay(str(job_id))
        response.status_code = status.HTTP_202_ACCEPTED
        return ProduceResponse(
            job_id=job.id,
            status=job.status,
            task_id=getattr(task, "id", None),
        )

    try:
        result = run_production(db, job_id, storage=storage, settings=settings)
    except JobNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Job not found"
        ) from exc
    except BriefMissingError as exc:
        raise _conflict("brief_missing", str(exc)) from exc
    except ChannelMissingError as exc:
        raise _conflict("channel_missing", str(exc)) from exc
    except RemediationError as exc:
        raise _conflict("remediation_unavailable", str(exc)) from exc
    except RetryLimitExceeded as exc:
        raise _conflict(
            "retry_limit_exceeded",
            str(exc),
            retry_count=exc.retry_count,
            limit=exc.limit,
        ) from exc
    except InvalidTransition as exc:
        raise _conflict(
            "invalid_transition",
            str(exc),
            **{"from": exc.current.value, "to": exc.target.value},
        ) from exc
    except CreatorStageError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "production_failed", "stage": exc.stage.value, "message": str(exc)},
        ) from exc

    db.refresh(job)
    video = latest_video(db, job_id)
    return ProduceResponse(
        job_id=job.id,
        status=job.status,
        created=result.created,
        manifest_key=result.manifest_key,
        video=video_summary(video),
    )


@router.get("/{job_id}", response_model=VideoDetail)
def get_video(job_id: UUID, db: Session = Depends(get_db)) -> VideoDetail:
    """Job state plus its latest produced Video row."""
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return VideoDetail(job=job_summary(job), video=video_summary(latest_video(db, job_id)))
