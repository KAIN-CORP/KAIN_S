"""Decision engine: verdict -> handoff files + job state + review queue.

Policy:

- any ``fail``  -> ``rejected/`` (manifest, report, fix instructions) and
  ``TESTING -> REJECTED``. When the Creator retry budget is exhausted the job
  goes to ``NEEDS_REVIEW`` with a review-queue item instead.
- only ``warn`` -> ``NEEDS_REVIEW`` + review item (auto-approve warns is OFF).
- all ``pass``  -> approved manifest in ``ready/`` and ``TESTING -> APPROVED``.
- sensitive topics (risk notes) always go to a human, even on all-pass.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.config import TesterSettings
from shared.db.models import Job, ReviewQueueItem, ReviewStatus, Video, VideoStatus
from shared.handoff import READY, READY_TEST, REJECTED, job_key, write_model
from shared.schemas import Brief, Manifest, ManifestStatus, TestReport, Verdict
from shared.state_machine import (
    MAX_TEST_RETRIES,
    JobState,
    RetryLimitExceeded,
    Transition,
    apply_transition,
)
from shared.storage import HandoffStorage

logger = logging.getLogger(__name__)

#: Auto-approving warnings would remove the human from the loop. OFF by default;
#: ``TesterSettings.auto_approve_warns`` can deliberately override it.
AUTO_APPROVE_WARNS = False

#: Outcomes reported by :func:`apply_decision`.
APPROVED = "approved"
REJECTED_OUTCOME = "rejected"
NEEDS_REVIEW = "needs_review"


@dataclass(frozen=True)
class Decision:
    """What the engine did with one report."""

    outcome: str
    job_status: JobState
    reason: str = ""
    review_item_id: UUID | None = None
    ready_manifest_key: str | None = None
    rejected_keys: tuple[str, ...] = field(default_factory=tuple)


def _summary(report: TestReport) -> str:
    parts = [f"{check.name.value}={check.verdict.value}" for check in report.checks]
    return ", ".join(parts)


def transition_job(
    db: Session,
    job: Job,
    target: JobState,
    *,
    actor: str,
    reason: str | None = None,
) -> Transition | None:
    """Validate + persist a transition and stage an audit row.

    Repeating the current state is an idempotent no-op (returns ``None``).
    The caller commits.
    """
    target = JobState(target)
    current = JobState(job.status)
    if current is target:
        return None
    transition = apply_transition(
        current,
        target,
        retry_count=job.retry_count,
        actor=actor,
        reason=reason,
    )
    job.status = transition.to_state
    job.retry_count = transition.retry_count
    record_audit(
        db,
        actor=actor,
        action="job.transition",
        entity_type="job",
        entity_id=job.id,
        details=transition.as_audit_details(),
    )
    return transition


def ensure_review_item(db: Session, job_id: UUID, *, reason: str) -> ReviewQueueItem:
    """Create or reopen the single review-queue row for a job."""
    item = db.scalar(select(ReviewQueueItem).where(ReviewQueueItem.job_id == job_id))
    if item is None:
        item = ReviewQueueItem(job_id=job_id, reason=reason, status=ReviewStatus.PENDING)
        db.add(item)
    else:
        item.reason = reason
        item.status = ReviewStatus.PENDING
        item.resolved_at = None
    db.flush()
    return item


def mark_video_approved(db: Session, job_id: UUID) -> int:
    """Set every video of the job to ``approved``; returns how many changed."""
    changed = 0
    for video in db.scalars(select(Video).where(Video.job_id == job_id)):
        if video.status is not VideoStatus.APPROVED:
            video.status = VideoStatus.APPROVED
            changed += 1
    return changed


def write_rejection_files(
    storage: HandoffStorage, job_id: UUID, manifest: Manifest, report: TestReport
) -> tuple[str, ...]:
    """Write ``rejected/<job_id>/{manifest,test_report,fix_instructions}``."""
    keys = [
        write_model(storage, job_key(REJECTED, job_id, "manifest.json"), manifest),
        write_model(storage, job_key(REJECTED, job_id, "test_report.json"), report),
    ]
    lines = [
        "AutoReel Tester -- fix instructions",
        f"Job: {job_id}",
        f"Overall: {report.overall.value}",
        "",
        *[f"- {instruction}" for instruction in report.fix_instructions],
        "",
        f"Disclaimer: {report.disclaimer}",
    ]
    key = job_key(REJECTED, job_id, "fix_instructions.txt")
    storage.write_bytes(key, "\n".join(lines).encode("utf-8"))
    keys.append(key)
    return tuple(keys)


def sensitive_reasons(brief: Brief | None, manifest: Manifest) -> list[str]:
    """Risk notes that force a human review regardless of the verdict."""
    reasons: list[str] = []
    if brief is not None and brief.risk_notes:
        reasons.append("Brief risk notes: " + "; ".join(brief.risk_notes))
    if manifest.risk_notes:
        reasons.append("Manifest risk notes: " + "; ".join(manifest.risk_notes))
    return reasons


def _approve(
    db: Session,
    storage: HandoffStorage,
    job: Job,
    manifest: Manifest,
    *,
    actor: str,
    reason: str,
) -> Decision:
    approved = manifest.model_copy(update={"status": ManifestStatus.APPROVED})
    ready_key = write_model(storage, job_key(READY, job.id, "manifest.json"), approved)
    # Keep the ready_test copy in sync so re-runs see the approved state.
    write_model(storage, job_key(READY_TEST, job.id, "manifest.json"), approved)
    transition_job(db, job, JobState.APPROVED, actor=actor, reason=reason)
    mark_video_approved(db, job.id)
    db.commit()
    db.refresh(job)
    logger.info(
        "test_decision",
        extra={
            "job_id": str(job.id),
            "decision": APPROVED,
            "job_status": JobState(job.status).value,
            "manifest_key": ready_key,
        },
    )
    return Decision(
        APPROVED, JobState(job.status), reason=reason, ready_manifest_key=ready_key
    )


def _review(
    db: Session,
    job: Job,
    *,
    reason: str,
    actor: str,
    rejected_keys: tuple[str, ...] = (),
) -> Decision:
    transition_job(db, job, JobState.NEEDS_REVIEW, actor=actor, reason=reason)
    item = ensure_review_item(db, job.id, reason=reason)
    db.commit()
    db.refresh(job)
    db.refresh(item)
    logger.info(
        "test_decision",
        extra={
            "job_id": str(job.id),
            "decision": NEEDS_REVIEW,
            "job_status": JobState(job.status).value,
            "review_item_id": str(item.id),
            "reason": reason,
        },
    )
    return Decision(
        NEEDS_REVIEW,
        JobState(job.status),
        reason=reason,
        review_item_id=item.id,
        rejected_keys=rejected_keys,
    )


def apply_decision(
    db: Session,
    storage: HandoffStorage,
    *,
    job: Job,
    manifest: Manifest,
    report: TestReport,
    brief: Brief | None = None,
    settings: TesterSettings | None = None,
    actor: str = "tester",
) -> Decision:
    """Apply the report to the job, handoff storage and review queue."""
    settings = settings or TesterSettings()
    current = JobState(job.status)

    # Only TESTING jobs are decided automatically. Anything else keeps its
    # state: a human-review job must not be auto-approved by a re-run.
    if current is not JobState.TESTING:
        if current is JobState.NEEDS_REVIEW:
            item = ensure_review_item(
                db, job.id, reason=f"Waiting for human review (job status {current.value})"
            )
            db.commit()
            return Decision(
                NEEDS_REVIEW, current, reason="Job is already waiting for human review",
                review_item_id=item.id,
            )
        return Decision(current.value.lower(), current, reason="Job is not in TESTING")

    sensitive = sensitive_reasons(brief, manifest)
    auto_approve_warns = settings.auto_approve_warns or AUTO_APPROVE_WARNS
    overall = report.overall

    if overall is Verdict.FAIL:
        rejected_keys = write_rejection_files(storage, job.id, manifest, report)
        reason = "Automatic tests failed: " + _summary(report)
        if job.retry_count >= MAX_TEST_RETRIES:
            return _review(
                db,
                job,
                reason=(
                    "Automatic tests failed after the Creator retry budget was "
                    f"exhausted ({job.retry_count}/{MAX_TEST_RETRIES}): " + _summary(report)
                ),
                actor=actor,
                rejected_keys=rejected_keys,
            )
        try:
            transition_job(db, job, JobState.REJECTED, actor=actor, reason=reason)
        except RetryLimitExceeded:
            return _review(
                db,
                job,
                reason="Retry limit reached; sending the failed job to human review",
                actor=actor,
                rejected_keys=rejected_keys,
            )
        db.commit()
        db.refresh(job)
        logger.info(
            "test_decision",
            extra={
                "job_id": str(job.id),
                "decision": REJECTED_OUTCOME,
                "job_status": JobState(job.status).value,
                "retry_count": job.retry_count,
            },
        )
        return Decision(
            REJECTED_OUTCOME,
            JobState(job.status),
            reason=reason,
            rejected_keys=rejected_keys,
        )

    if overall is Verdict.WARN and not auto_approve_warns:
        return _review(
            db,
            job,
            reason="Warnings require human review: " + _summary(report),
            actor=actor,
        )

    if sensitive and settings.sensitive_topics_require_review:
        return _review(
            db,
            job,
            reason="Sensitive topic requires human review: " + " | ".join(sensitive),
            actor=actor,
        )

    if overall is Verdict.WARN:
        return _approve(
            db,
            storage,
            job,
            manifest,
            actor=actor,
            reason="Warnings auto-approved by configuration: " + _summary(report),
        )
    return _approve(
        db,
        storage,
        job,
        manifest,
        actor=actor,
        reason="All automatic checks passed",
    )
