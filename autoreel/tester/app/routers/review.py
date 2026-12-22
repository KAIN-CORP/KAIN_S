"""Human review queue endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_storage
from app.review import (
    InvalidReviewState,
    ReviewNotFound,
    decide_review,
    list_pending_reviews,
)
from app.schemas import ReviewDecisionIn, ReviewDecisionOut, ReviewItemOut
from shared.storage import HandoffStorage

router = APIRouter(prefix="/api/v1/review", tags=["review"])


@router.get("", response_model=list[ReviewItemOut])
def list_review(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    storage: HandoffStorage = Depends(get_storage),
) -> list[ReviewItemOut]:
    """Pending review items with a job/video summary."""
    return list_pending_reviews(db, storage, limit=limit, offset=offset)


@router.post("/{job_id}/decision", response_model=ReviewDecisionOut)
def review_decision(
    job_id: UUID,
    payload: ReviewDecisionIn,
    db: Session = Depends(get_db),
    storage: HandoffStorage = Depends(get_storage),
) -> ReviewDecisionOut:
    """Approve or reject a job waiting for a human."""
    try:
        result = decide_review(
            db,
            storage,
            job_id,
            decision=payload.decision,
            notes=payload.notes,
            reviewer_id=payload.reviewer_id,
        )
    except ReviewNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except InvalidReviewState as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    return ReviewDecisionOut(
        job_id=result.job_id,
        job_status=result.job_status,
        review_status=result.review_status.value,
        manifest_key=result.manifest_key,
        notes=result.notes,
    )
