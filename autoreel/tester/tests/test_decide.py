"""Decision-engine tests: pass -> ready, fail -> rejected, warn/sensitive/retry -> review."""

from __future__ import annotations

from sqlalchemy import select

from app.config import TesterSettings as Settings
from app.decide import AUTO_APPROVE_WARNS
from app.runner import run_test_job
from shared.db.models import Job, ReviewQueueItem, ReviewStatus, Video, VideoStatus
from shared.handoff import READY, READY_TEST, REJECTED, job_key, read_model
from shared.schemas import Manifest, ManifestStatus, TestReport, Verdict
from shared.state_machine import JobState
from tests.helpers import make_brief, make_script, seed_ready_job


def test_all_pass_sample_is_approved(db, storage, channel) -> None:
    seeded = seed_ready_job(db, storage, channel)
    result = run_test_job(db, storage, seeded["job"].id)

    assert result.report.overall is Verdict.PASS, result.report
    assert result.decision.outcome == "approved"

    job = db.get(Job, seeded["job"].id)
    assert job.status == JobState.APPROVED
    assert storage.exists(job_key(READY, job.id, "manifest.json"))
    approved = read_model(storage, job_key(READY, job.id, "manifest.json"), Manifest)
    assert approved.status is ManifestStatus.APPROVED
    updated = read_model(storage, job_key(READY_TEST, job.id, "manifest.json"), Manifest)
    assert updated.status is ManifestStatus.APPROVED

    video = db.scalar(select(Video).where(Video.job_id == job.id))
    assert video.status is VideoStatus.APPROVED


def test_technical_fail_rejects_and_writes_files(db, storage, channel) -> None:
    seeded = seed_ready_job(db, storage, channel, with_video=False)
    result = run_test_job(db, storage, seeded["job"].id)

    assert result.report.overall is Verdict.FAIL
    assert result.decision.outcome == "rejected"
    job = db.get(Job, seeded["job"].id)
    assert job.status == JobState.REJECTED
    assert job.retry_count == 1

    for filename in ("manifest.json", "test_report.json", "fix_instructions.txt"):
        assert storage.exists(job_key(REJECTED, job.id, filename))
    report = read_model(storage, job_key(REJECTED, job.id, "test_report.json"), TestReport)
    assert report.overall is Verdict.FAIL
    assert report.fix_instructions


def test_warn_goes_to_review(db, storage, channel) -> None:
    script = make_script(assets=[{"name": "clip.mp4"}])  # no license -> copyright warn
    seeded = seed_ready_job(db, storage, channel, script=script)
    result = run_test_job(db, storage, seeded["job"].id)

    assert result.report.overall is Verdict.WARN
    assert result.decision.outcome == "needs_review"
    job = db.get(Job, seeded["job"].id)
    assert job.status == JobState.NEEDS_REVIEW
    item = db.scalar(select(ReviewQueueItem).where(ReviewQueueItem.job_id == job.id))
    assert item is not None
    assert item.status is ReviewStatus.PENDING


def test_retry_exhausted_goes_to_review(db, storage, channel) -> None:
    seeded = seed_ready_job(db, storage, channel, with_video=False, retry_count=2)
    result = run_test_job(db, storage, seeded["job"].id)

    assert result.report.overall is Verdict.FAIL
    assert result.decision.outcome == "needs_review"
    job = db.get(Job, seeded["job"].id)
    assert job.status == JobState.NEEDS_REVIEW
    item = db.scalar(select(ReviewQueueItem).where(ReviewQueueItem.job_id == job.id))
    assert item is not None and item.status is ReviewStatus.PENDING
    assert "retry budget" in result.decision.reason


def test_sensitive_topic_goes_to_review_even_when_all_pass(db, storage, channel) -> None:
    brief = make_brief(channel.id, risk_notes=["Names a real private person"])
    seeded = seed_ready_job(db, storage, channel, brief=brief)
    result = run_test_job(db, storage, seeded["job"].id)

    assert result.report.overall is Verdict.PASS
    assert result.decision.outcome == "needs_review"
    job = db.get(Job, seeded["job"].id)
    assert job.status == JobState.NEEDS_REVIEW
    item = db.scalar(select(ReviewQueueItem).where(ReviewQueueItem.job_id == job.id))
    assert item is not None


def test_auto_approve_warns_flag(db, storage, channel) -> None:
    script = make_script(assets=[{"name": "clip.mp4"}])
    seeded = seed_ready_job(db, storage, channel, script=script)
    result = run_test_job(
        db,
        storage,
        seeded["job"].id,
        settings=Settings(auto_approve_warns=True),
    )

    assert result.report.overall is Verdict.WARN
    assert result.decision.outcome == "approved"
    assert db.get(Job, seeded["job"].id).status == JobState.APPROVED


def test_auto_approve_warns_defaults_off() -> None:
    assert AUTO_APPROVE_WARNS is False
    assert Settings().auto_approve_warns is False


def test_needs_review_job_is_not_auto_approved(db, storage, channel) -> None:
    seeded = seed_ready_job(db, storage, channel, status=JobState.NEEDS_REVIEW)
    result = run_test_job(db, storage, seeded["job"].id)

    assert result.decision.outcome == "needs_review"
    assert db.get(Job, seeded["job"].id).status == JobState.NEEDS_REVIEW
