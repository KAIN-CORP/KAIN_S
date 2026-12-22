"""Kill switch and control-plane tests."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.services.control import KillSwitchEngaged, ensure_running, get_kill_switch, set_kill_switch
from shared.db.models import AuditLog


def test_kill_switch_defaults_to_released(client: TestClient, owner_headers: dict[str, str]) -> None:
    response = client.get("/api/v1/settings/kill-switch", headers=owner_headers)
    assert response.status_code == 200
    assert response.json()["engaged"] is False


def test_kill_switch_lifecycle_is_audited(
    client: TestClient, owner_headers: dict[str, str], db: Session
) -> None:
    engaged = client.put(
        "/api/v1/settings/kill-switch",
        headers=owner_headers,
        json={"engaged": True, "reason": "provider outage"},
    )
    assert engaged.status_code == 200
    assert engaged.json()["engaged"] is True
    assert engaged.json()["reason"] == "provider outage"

    current = client.get("/api/v1/settings/kill-switch", headers=owner_headers)
    assert current.json()["engaged"] is True

    audit = db.scalar(select(AuditLog).where(AuditLog.action == "kill_switch.engaged"))
    assert audit is not None
    assert audit.details["reason"] == "provider outage"

    released = client.put(
        "/api/v1/settings/kill-switch",
        headers=owner_headers,
        json={"engaged": False, "reason": "resolved"},
    )
    assert released.json()["engaged"] is False


def test_reviewer_cannot_toggle_kill_switch(
    client: TestClient, reviewer_headers: dict[str, str]
) -> None:
    response = client.put(
        "/api/v1/settings/kill-switch",
        headers=reviewer_headers,
        json={"engaged": True, "reason": "nope"},
    )
    assert response.status_code == 403


def test_ensure_running_raises_when_engaged(db: Session) -> None:
    ensure_running(db)  # released by default
    set_kill_switch(db, engaged=True, reason="stop", actor=None)
    assert get_kill_switch(db)["engaged"] is True
    with pytest.raises(KillSwitchEngaged, match="stop"):
        ensure_running(db)
