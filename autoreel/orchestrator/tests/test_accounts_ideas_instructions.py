"""Accounts, ideas (incl. force-make) and daily instructions API tests."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.deps import get_storage
from shared.db.models import Channel, Idea, IdeaStatus
from shared.handoff import brief_key, read_model
from shared.schemas import Brief
from shared.storage import LocalStorage


def test_connected_account_lifecycle(
    client: TestClient,
    owner_headers: dict[str, str],
    reviewer_headers: dict[str, str],
    channel: Channel,
) -> None:
    created = client.post(
        "/api/v1/accounts",
        headers=owner_headers,
        json={"platform": "youtube", "profile_ref": "yt-main", "channel_id": str(channel.id)},
    )
    assert created.status_code == 201
    account = created.json()
    assert account["login_status"] == "unknown"

    duplicate = client.post(
        "/api/v1/accounts",
        headers=owner_headers,
        json={"platform": "youtube", "profile_ref": "yt-main"},
    )
    assert duplicate.status_code == 409

    listed = client.get("/api/v1/accounts", headers=reviewer_headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    updated = client.patch(
        f"/api/v1/accounts/{account['id']}",
        headers=owner_headers,
        json={"login_status": "logged_in"},
    )
    assert updated.status_code == 200
    assert updated.json()["login_status"] == "logged_in"
    assert updated.json()["last_checked_at"] is not None

    forbidden = client.patch(
        f"/api/v1/accounts/{account['id']}",
        headers=reviewer_headers,
        json={"login_status": "expired"},
    )
    assert forbidden.status_code == 403

    deleted = client.delete(f"/api/v1/accounts/{account['id']}", headers=owner_headers)
    assert deleted.status_code == 204


def test_idea_triage_and_force_make(
    client: TestClient,
    app,
    owner_headers: dict[str, str],
    reviewer_headers: dict[str, str],
    channel: Channel,
    db: Session,
    tmp_path: Path,
) -> None:
    storage = LocalStorage(tmp_path / "handoff")
    app.dependency_overrides[get_storage] = lambda: storage

    idea = Idea(
        channel_id=channel.id,
        topic="The Wow Signal",
        score=77.0,
        sources=[{"title": "Wow signal notes", "url": "https://example.org/wow"}],
        status=IdeaStatus.NEW,
    )
    db.add(idea)
    db.commit()
    db.refresh(idea)

    listed = client.get("/api/v1/ideas", headers=owner_headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    forbidden = client.patch(
        f"/api/v1/ideas/{idea.id}", headers=reviewer_headers, json={"status": "accepted"}
    )
    assert forbidden.status_code == 403

    accepted = client.patch(
        f"/api/v1/ideas/{idea.id}", headers=owner_headers, json={"status": "accepted"}
    )
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "accepted"

    forced = client.post(f"/api/v1/ideas/{idea.id}/job", headers=owner_headers)
    assert forced.status_code == 201
    job = forced.json()
    assert job["status"] == "BRIEFED"

    replay = client.post(f"/api/v1/ideas/{idea.id}/job", headers=owner_headers)
    assert replay.status_code == 200
    assert replay.json()["id"] == job["id"]

    brief = read_model(storage, brief_key(job["brief_id"]), Brief)
    assert brief.topic == "The Wow Signal"
    assert any("FORCED BY OWNER" in note for note in brief.risk_notes)


def test_daily_instructions(
    client: TestClient,
    owner_headers: dict[str, str],
    reviewer_headers: dict[str, str],
    channel: Channel,
) -> None:
    today = date.today().isoformat()
    created = client.post(
        "/api/v1/instructions",
        headers=owner_headers,
        json={"content": "Focus on space mysteries", "channel_id": str(channel.id)},
    )
    assert created.status_code == 201
    instruction = created.json()
    assert instruction["channel_id"] == str(channel.id)

    listed = client.get(
        f"/api/v1/instructions?date={today}", headers=reviewer_headers
    )
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    forbidden = client.post(
        "/api/v1/instructions",
        headers=reviewer_headers,
        json={"content": "nope"},
    )
    assert forbidden.status_code == 403

    deleted = client.delete(
        f"/api/v1/instructions/{instruction['id']}", headers=owner_headers
    )
    assert deleted.status_code == 204
    assert client.get(f"/api/v1/instructions?date={today}", headers=owner_headers).json() == []
    all_rows = client.get(
        f"/api/v1/instructions?date={today}&active_only=false", headers=owner_headers
    )
    assert len(all_rows.json()) == 1
