"""API tests: test runs, reports, review queue approve/reject."""

from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from shared.db.models import AuditLog, Job, ReviewQueueItem, ReviewStatus
from shared.handoff import READY, job_key
from shared.schemas import TestReport, Verdict
from shared.state_machine import JobState
from shared.storage import HandoffStorage
from tests.helpers import SAMPLE_TITLE, make_script, seed_job, seed_ready_job


def test_healthz(client: TestClient) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "tester"}


def test_run_sync_and_read_report(
    client: TestClient, db: Session, storage: HandoffStorage, channel
) -> None:
    seeded = seed_ready_job(db, storage, channel)
    response = client.post(f"/api/v1/tests/{seeded['job'].id}/run?sync=true")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["overall"] == "pass"
    assert body["decision"] == "approved"
    assert body["review_required"] is False
    assert len(body["checks"]) == 8
    assert body["disclaimer"] == "Automated risk check, not legal advice."

    report_response = client.get(f"/api/v1/tests/{seeded['job'].id}/report")
    assert report_response.status_code == 200
    report = TestReport.model_validate(report_response.json())
    assert report.overall is Verdict.PASS
    assert len(report.checks) == 8


def test_run_unknown_job_is_404(client: TestClient) -> None:
    response = client.post(f"/api/v1/tests/{uuid4()}/run?sync=true")
    assert response.status_code == 404


def test_run_without_manifest_is_404(
    client: TestClient, db: Session, channel
) -> None:
    job = seed_job(db, channel)
    response = client.post(f"/api/v1/tests/{job.id}/run?sync=true")
    assert response.status_code == 404


def test_report_missing_is_404(client: TestClient) -> None:
    assert client.get(f"/api/v1/tests/{uuid4()}/report").status_code == 404


def _seed_review_job(db: Session, storage: HandoffStorage, channel) -> dict:
    """Run a warn-producing job so it lands in the human review queue."""
    script = make_script(assets=[{"name": "clip.mp4"}])  # missing license -> warn
    seeded = seed_ready_job(db, storage, channel, script=script)
    from app.runner import run_test_job

    result = run_test_job(db, storage, seeded["job"].id)
    assert result.decision.outcome == "needs_review"
    return seeded


def test_review_list_and_approve_moves_manifest(
    client: TestClient, db: Session, storage: HandoffStorage, channel
) -> None:
    seeded = _seed_review_job(db, storage, channel)

    listed = client.get("/api/v1/review")
    assert listed.status_code == 200
    items = listed.json()
    assert len(items) == 1
    assert items[0]["job_id"] == str(seeded["job"].id)
    assert items[0]["video_title"] == SAMPLE_TITLE
    assert items[0]["status"] == "pending"

    reviewer_id = str(uuid4())
    decision = client.post(
        f"/api/v1/review/{seeded['job'].id}/decision",
        json={"decision": "approve", "notes": "looks fine", "reviewer_id": reviewer_id},
    )
    assert decision.status_code == 200, decision.text
    body = decision.json()
    assert body["job_status"] == "APPROVED"
    assert body["review_status"] == "approved"
    assert body["manifest_key"] == f"ready/{seeded['job'].id}/manifest.json"

    assert storage.exists(job_key(READY, seeded["job"].id, "manifest.json"))
    db.expire_all()
    job = db.get(Job, seeded["job"].id)
    assert job.status == JobState.APPROVED
    item = db.scalar(
        select(ReviewQueueItem).where(ReviewQueueItem.job_id == seeded["job"].id)
    )
    assert item.status is ReviewStatus.APPROVED
    audit = db.scalar(select(AuditLog).where(AuditLog.action == "review.approved"))
    assert audit is not None
    assert reviewer_id in str(audit.details["reviewer_id"])


def test_review_reject_returns_job_to_rejected(
    client: TestClient, db: Session, storage: HandoffStorage, channel
) -> None:
    seeded = _seed_review_job(db, storage, channel)
    response = client.post(
        f"/api/v1/review/{seeded['job'].id}/decision",
        json={"decision": "reject", "notes": "not accurate"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["job_status"] == "REJECTED"
    db.expire_all()
    job = db.get(Job, seeded["job"].id)
    assert job.status == JobState.REJECTED
    audit = db.scalar(select(AuditLog).where(AuditLog.action == "review.rejected"))
    assert audit is not None


def test_review_reject_with_exhausted_retries_stays_in_review(
    client: TestClient, db: Session, storage: HandoffStorage, channel
) -> None:
    script = make_script(assets=[{"name": "clip.mp4"}])
    seeded = seed_ready_job(db, storage, channel, script=script, retry_count=3)
    from app.runner import run_test_job

    run_test_job(db, storage, seeded["job"].id)

    response = client.post(
        f"/api/v1/review/{seeded['job'].id}/decision",
        json={"decision": "reject"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["job_status"] == "NEEDS_REVIEW"
    db.expire_all()
    assert db.get(Job, seeded["job"].id).status == JobState.NEEDS_REVIEW


def test_review_decision_without_item_is_404(client: TestClient, db: Session, channel) -> None:
    job = seed_job(db, channel, status=JobState.NEEDS_REVIEW)
    response = client.post(
        f"/api/v1/review/{job.id}/decision", json={"decision": "approve"}
    )
    assert response.status_code == 404


def test_review_decision_on_wrong_state_is_409(
    client: TestClient, db: Session, channel
) -> None:
    job = seed_job(db, channel, status=JobState.TESTING)
    db.add(ReviewQueueItem(job_id=job.id, reason="seeded", status=ReviewStatus.PENDING))
    db.commit()
    response = client.post(
        f"/api/v1/review/{job.id}/decision", json={"decision": "approve"}
    )
    assert response.status_code == 409
