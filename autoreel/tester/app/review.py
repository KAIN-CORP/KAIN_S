"""Human review queue: listing pending items and approve/reject decisions."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.decide import mark_video_approved, transition_job
from app.schemas import ReviewItemOut
from shared.db.models import Job, ReviewQueueItem, ReviewStatus, Video
from shared.handoff import READY, READY_TEST, REJECTED, job_key, read_model, write_model
from shared.schemas import Manifest, ManifestStatus
from shared.state_machine import MAX_TEST_RETRIES, JobState
from shared.storage import HandoffStorage

logger = logging.getLogger(__name__)


class ReviewNotFound(LookupError):
    """No job/review item/manifest for the requested job."""


class InvalidReviewState(RuntimeError):
    """The job is not waiting for a human decision."""


@dataclass(frozen=True)
class ReviewResult:
    """Outcome of one human decision."""

    job_id: UUID
    job_status: JobState
    review_status: ReviewStatus
    manifest_key: str | None = None
    notes: str = ""


def _video_for_job(db: Session, job_id: UUID) -> Video | None:
    return db.scalar(
        select(Video).where(Video.job_id == job_id).order_by(Video.created_at.desc())
    )


def _manifest_title(storage: HandoffStorage, job_id: UUID) -> str | None:
    for stage in (READY_TEST, REJECTED, READY):
        key = job_key(stage, job_id, "manifest.json")
        if not storage.exists(key):
            continue
        try:
            return read_model(storage, key, Manifest).title
        except Exception:
            continue
    return None


def list_pending_reviews(
    db: Session, storage: HandoffStorage, *, limit: int = 50, offset: int = 0
) -> list[ReviewItemOut]:
    """Pending review items with a job/video summary for the dashboard."""
    items = db.scalars(
        select(ReviewQueueItem)
        .where(ReviewQueueItem.status == ReviewStatus.PENDING)
        .order_by(ReviewQueueItem.created_at.asc())
        .limit(limit)
        .offset(offset)
    )
    results: list[ReviewItemOut] = []
    for item in items:
        job = db.get(Job, item.job_id)
        video = _video_for_job(db, item.job_id)
        title = None
        if video is not None and isinstance(video.metadata_, dict):
            title = video.metadata_.get("title")
        if not title:
            title = _manifest_title(storage, item.job_id)
        results.append(
            ReviewItemOut(
                id=item.id,
                job_id=item.job_id,
                reason=item.reason,
                status=item.status.value,
                created_at=item.created_at,
                job_status=JobState(job.status) if job is not None else JobState.NEEDS_REVIEW,
                retry_count=job.retry_count if job is not None else 0,
                video_id=video.id if video is not None else None,
                video_title=title,
            )
        )
    return results


def _load_review_manifest(storage: HandoffStorage, job_id: UUID) -> Manifest:
    for stage in (READY_TEST, REJECTED):
        key = job_key(stage, job_id, "manifest.json")
        if storage.exists(key):
            return read_model(storage, key, Manifest)
    raise ReviewNotFound(f"No manifest for job {job_id} in ready_test/ or rejected/")


def decide_review(
    db: Session,
    storage: HandoffStorage,
    job_id: UUID,
    *,
    decision: str,
    notes: str = "",
    reviewer_id: UUID | None = None,
) -> ReviewResult:
    """Apply a human approve/reject decision and write audit rows.

    Approve moves the manifest to ``ready/`` and the job
    ``NEEDS_REVIEW -> APPROVED``. Reject returns the job to ``REJECTED`` unless
    the Creator retry budget is exhausted, in which case it stays in review.
    """
    job = db.get(Job, job_id)
    if job is None:
        raise ReviewNotFound(f"Job {job_id} not found")
    item = db.scalar(select(ReviewQueueItem).where(ReviewQueueItem.job_id == job_id))
    if item is None:
        raise ReviewNotFound(f"No review item for job {job_id}")
    if JobState(job.status) is not JobState.NEEDS_REVIEW:
        raise InvalidReviewState(
            f"Job {job_id} is {JobState(job.status).value}, not NEEDS_REVIEW"
        )

    actor = f"reviewer:{reviewer_id}" if reviewer_id else "reviewer"
    now = datetime.now(timezone.utc)

    if decision == "approve":
        manifest = _load_review_manifest(storage, job_id)
        approved = manifest.model_copy(update={"status": ManifestStatus.APPROVED})
        ready_key = write_model(storage, job_key(READY, job_id, "manifest.json"), approved)
        ready_test_key = job_key(READY_TEST, job_id, "manifest.json")
        if storage.exists(ready_test_key):
            write_model(storage, ready_test_key, approved)
        transition_job(
            db,
            job,
            JobState.APPROVED,
            actor=actor,
            reason=f"Human review approved: {notes}" if notes else "Human review approved",
        )
        mark_video_approved(db, job_id)
        item.status = ReviewStatus.APPROVED
        item.resolved_at = now
        record_audit(
            db,
            actor=actor,
            action="review.approved",
            entity_type="review_queue",
            entity_id=item.id,
            details={
                "job_id": str(job_id),
                "notes": notes,
                "reviewer_id": str(reviewer_id) if reviewer_id else None,
                "manifest_key": ready_key,
            },
        )
        db.commit()
        db.refresh(job)
        db.refresh(item)
        logger.info(
            "review_decision",
            extra={"job_id": str(job_id), "decision": "approve", "job_status": job.status.value},
        )
        return ReviewResult(
            job_id=job_id,
            job_status=JobState(job.status),
            review_status=item.status,
            manifest_key=ready_key,
            notes=notes,
        )

    # Reject. TESTING/NEEDS_REVIEW -> REJECTED is legal, but when the Creator
    # has no retries left the job stays in front of a human instead.
    stayed_in_review = job.retry_count > MAX_TEST_RETRIES
    if not stayed_in_review:
        transition_job(
            db,
            job,
            JobState.REJECTED,
            actor=actor,
            reason=f"Human review rejected: {notes}" if notes else "Human review rejected",
        )
    item.status = ReviewStatus.REJECTED
    item.resolved_at = now
    record_audit(
        db,
        actor=actor,
        action="review.rejected",
        entity_type="review_queue",
        entity_id=item.id,
        details={
            "job_id": str(job_id),
            "notes": notes,
            "reviewer_id": str(reviewer_id) if reviewer_id else None,
            "retry_count": job.retry_count,
            "stayed_in_review": stayed_in_review,
        },
    )
    db.commit()
    db.refresh(job)
    db.refresh(item)
    logger.info(
        "review_decision",
        extra={
            "job_id": str(job_id),
            "decision": "reject",
            "job_status": job.status.value,
            "stayed_in_review": stayed_in_review,
        },
    )
    return ReviewResult(
        job_id=job_id,
        job_status=JobState(job.status),
        review_status=item.status,
        notes=notes,
    )
