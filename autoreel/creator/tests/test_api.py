"""API tests: produce (sync + queued), detail endpoint and error mapping."""

from __future__ import annotations

from fastapi.testclient import TestClient
from shared.state_machine import JobState
from sqlalchemy.orm import Session


def test_healthz(client: TestClient) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "creator"}


def test_produce_sync_then_fetch_detail(client: TestClient, job, db: Session) -> None:
    response = client.post(f"/api/v1/videos/{job.id}/produce?sync=true")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "CREATED"
    assert body["created"] is True
    assert body["manifest_key"].endswith("manifest.json")
    assert body["video"]["file_url"].endswith("video.mp4")

    detail = client.get(f"/api/v1/videos/{job.id}")
    assert detail.status_code == 200
    payload = detail.json()
    assert payload["job"]["status"] == "CREATED"
    assert payload["video"]["id"] == body["video"]["id"]
    assert payload["video"]["metadata"]["title_variants"]


def test_produce_is_idempotent_for_created_jobs(client: TestClient, job) -> None:
    first = client.post(f"/api/v1/videos/{job.id}/produce?sync=true").json()
    second = client.post(f"/api/v1/videos/{job.id}/produce?sync=true").json()

    assert first["created"] is True
    assert second["created"] is False
    assert second["video"]["id"] == first["video"]["id"]


def test_produce_queues_celery_task(client: TestClient, job, monkeypatch) -> None:
    class FakeTask:
        id = "task-123"

    monkeypatch.setattr("app.tasks.produce_job.delay", lambda job_id: FakeTask())

    response = client.post(f"/api/v1/videos/{job.id}/produce")
    assert response.status_code == 202
    assert response.json()["task_id"] == "task-123"


def test_produce_rejects_invalid_state(client: TestClient, job, db: Session) -> None:
    job.status = JobState.TESTING
    db.commit()

    response = client.post(f"/api/v1/videos/{job.id}/produce?sync=true")
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "invalid_transition"


def test_produce_without_brief_payload_is_conflict(
    client: TestClient, job_factory, brief_factory
) -> None:
    orphan = job_factory(brief_factory())  # brief never written to storage

    response = client.post(f"/api/v1/videos/{orphan.id}/produce?sync=true")
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "brief_missing"


def test_unknown_job_is_404(client: TestClient) -> None:
    missing = "00000000-0000-0000-0000-000000000000"
    assert client.get(f"/api/v1/videos/{missing}").status_code == 404
    assert client.post(f"/api/v1/videos/{missing}/produce?sync=true").status_code == 404
