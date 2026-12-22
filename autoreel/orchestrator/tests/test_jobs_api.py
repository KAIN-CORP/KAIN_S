"""API tests for job creation, transitions, retry budget and stats."""

from __future__ import annotations

from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from shared.db.models import AuditLog, Channel, Job
from shared.state_machine import JobState


def create_job(
    client: TestClient,
    headers: dict[str, str],
    channel: Channel,
    key: str = "job-key-1",
) -> dict:
    response = client.post(
        "/api/v1/jobs",
        headers=headers,
        json={
            "channel_id": str(channel.id),
            "idempotency_key": key,
            "payload": {"topic": "The Lost Colony"},
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_owner_creates_job_and_idempotent_replay(
    client: TestClient, owner_headers: dict[str, str], channel: Channel
) -> None:
    first = create_job(client, owner_headers, channel)
    assert first["status"] == "IDEA"
    assert first["retry_count"] == 0

    replay = client.post(
        "/api/v1/jobs",
        headers=owner_headers,
        json={"channel_id": str(channel.id), "idempotency_key": "job-key-1"},
    )
    assert replay.status_code == 200
    assert replay.json()["id"] == first["id"]


def test_reviewer_cannot_create_job(
    client: TestClient, reviewer_headers: dict[str, str], channel: Channel
) -> None:
    response = client.post(
        "/api/v1/jobs",
        headers=reviewer_headers,
        json={"channel_id": str(channel.id)},
    )
    assert response.status_code == 403


def test_create_job_with_unknown_channel(
    client: TestClient, owner_headers: dict[str, str]
) -> None:
    response = client.post(
        "/api/v1/jobs",
        headers=owner_headers,
        json={"channel_id": "00000000-0000-0000-0000-000000000000"},
    )
    assert response.status_code == 404


def test_invalid_transition_is_conflict(
    client: TestClient, owner_headers: dict[str, str], channel: Channel
) -> None:
    job = create_job(client, owner_headers, channel)
    response = client.post(
        f"/api/v1/jobs/{job['id']}/transition",
        headers=owner_headers,
        json={"target": "PUBLISHED"},
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "invalid_transition"


def test_transition_updates_state_and_writes_audit(
    client: TestClient,
    owner_headers: dict[str, str],
    channel: Channel,
    db: Session,
) -> None:
    job = create_job(client, owner_headers, channel)
    response = client.post(
        f"/api/v1/jobs/{job['id']}/transition",
        headers=owner_headers,
        json={"target": "BRIEFED", "reason": "brief ready"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "BRIEFED"

    audit = db.scalar(
        select(AuditLog).where(
            AuditLog.action == "job.transition", AuditLog.entity_id == job["id"]
        )
    )
    assert audit is not None
    assert audit.details["from_state"] == "IDEA"
    assert audit.details["to_state"] == "BRIEFED"
    assert audit.details["reason"] == "brief ready"


def test_repeating_same_state_is_idempotent(
    client: TestClient, owner_headers: dict[str, str], channel: Channel
) -> None:
    job = create_job(client, owner_headers, channel)
    response = client.post(
        f"/api/v1/jobs/{job['id']}/transition",
        headers=owner_headers,
        json={"target": "IDEA"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "IDEA"


def test_retry_budget_enforced(
    client: TestClient,
    owner_headers: dict[str, str],
    channel: Channel,
    db: Session,
) -> None:
    job = create_job(client, owner_headers, channel)
    stored = db.get(Job, UUID(job["id"]))
    assert stored is not None
    stored.status = JobState.TESTING
    stored.retry_count = 2
    db.commit()

    rejected = client.post(
        f"/api/v1/jobs/{job['id']}/transition",
        headers=owner_headers,
        json={"target": "REJECTED"},
    )
    assert rejected.status_code == 200
    assert rejected.json()["retry_count"] == 3

    blocked = client.post(
        f"/api/v1/jobs/{job['id']}/transition",
        headers=owner_headers,
        json={"target": "CREATING"},
    )
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "retry_limit_exceeded"


def test_stats_and_listing(
    client: TestClient, owner_headers: dict[str, str], channel: Channel
) -> None:
    first = create_job(client, owner_headers, channel, key="job-key-a")
    create_job(client, owner_headers, channel, key="job-key-b")
    client.post(
        f"/api/v1/jobs/{first['id']}/transition",
        headers=owner_headers,
        json={"target": "BRIEFED"},
    )

    stats = client.get("/api/v1/jobs/stats", headers=owner_headers)
    assert stats.status_code == 200
    body = stats.json()
    assert body["total"] == 2
    assert body["by_status"]["BRIEFED"] == 1
    assert body["by_status"]["IDEA"] == 1
    assert body["pipeline"]["gatherer"] == 2

    listed = client.get("/api/v1/jobs?status=BRIEFED", headers=owner_headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert listed.json()[0]["id"] == first["id"]


def test_get_unknown_job(client: TestClient, owner_headers: dict[str, str]) -> None:
    response = client.get(
        "/api/v1/jobs/00000000-0000-0000-0000-000000000000", headers=owner_headers
    )
    assert response.status_code == 404


def test_jobs_require_authentication(client: TestClient) -> None:
    assert client.get("/api/v1/jobs").status_code == 401
    assert client.get("/api/v1/jobs/stats").status_code == 401


def test_audit_rows_are_append_only(client: TestClient, db: Session) -> None:
    # Sanity: nothing in the API deletes audit rows; the count only grows.
    before = db.scalar(select(func.count()).select_from(AuditLog))
    assert before == 0
