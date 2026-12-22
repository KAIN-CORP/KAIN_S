"""Channel CRUD/pause and alert feed tests."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.services.alerts import record_alert
from shared.db.models import AlertSeverity


def test_channel_lifecycle_and_pause(
    client: TestClient, owner_headers: dict[str, str], reviewer_headers: dict[str, str]
) -> None:
    created = client.post(
        "/api/v1/channels",
        headers=owner_headers,
        json={"name": "Space Facts", "niche": "space", "daily_quota": 2},
    )
    assert created.status_code == 201
    channel = created.json()
    assert channel["is_active"] is True

    duplicate = client.post(
        "/api/v1/channels",
        headers=owner_headers,
        json={"name": "Space Facts", "niche": "space"},
    )
    assert duplicate.status_code == 409

    paused = client.patch(
        f"/api/v1/channels/{channel['id']}",
        headers=owner_headers,
        json={"is_active": False, "daily_quota": 1},
    )
    assert paused.status_code == 200
    assert paused.json()["is_active"] is False
    assert paused.json()["daily_quota"] == 1

    listed = client.get("/api/v1/channels", headers=reviewer_headers)
    assert len(listed.json()) == 1

    forbidden = client.post(
        "/api/v1/channels",
        headers=reviewer_headers,
        json={"name": "Nope", "niche": "nope"},
    )
    assert forbidden.status_code == 403


def test_alert_feed_and_acknowledge(
    client: TestClient, owner_headers: dict[str, str], db: Session
) -> None:
    event = record_alert(
        db,
        code="job.failed",
        severity=AlertSeverity.CRITICAL,
        message="Job exploded",
        dedupe_key="job:1:failed",
    )
    assert event is not None
    duplicate = record_alert(
        db,
        code="job.failed",
        severity=AlertSeverity.CRITICAL,
        message="Job exploded again",
        dedupe_key="job:1:failed",
    )
    assert duplicate is None
    db.commit()

    feed = client.get("/api/v1/alerts", headers=owner_headers)
    assert feed.status_code == 200
    assert len(feed.json()) == 1
    alert_id = feed.json()[0]["id"]

    ack = client.post(f"/api/v1/alerts/{alert_id}/acknowledge", headers=owner_headers)
    assert ack.status_code == 200
    assert ack.json()["acknowledged_at"] is not None

    pending = client.get(
        "/api/v1/alerts?unacknowledged_only=true", headers=owner_headers
    )
    assert pending.json() == []


def test_job_audit_endpoint(
    client: TestClient, owner_headers: dict[str, str], channel
) -> None:
    job = client.post(
        "/api/v1/jobs",
        headers=owner_headers,
        json={"channel_id": str(channel.id), "idempotency_key": "audit-job"},
    ).json()
    client.post(
        f"/api/v1/jobs/{job['id']}/transition",
        headers=owner_headers,
        json={"target": "BRIEFED"},
    )
    audit = client.get(f"/api/v1/jobs/{job['id']}/audit", headers=owner_headers)
    assert audit.status_code == 200
    actions = [entry["action"] for entry in audit.json()]
    assert "job.created" in actions
    assert "job.transition" in actions
