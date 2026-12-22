"""Kill switch and control-plane settings."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.services.audit import record_audit
from shared.db.base import utcnow
from shared.db.models import SystemSetting

KILL_SWITCH_KEY = "kill_switch"


class KillSwitchEngaged(Exception):
    """Raised before dispatching work while the global stop is engaged."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(f"Kill switch engaged: {reason or 'no reason given'}")


def get_kill_switch(db: Session) -> dict[str, Any]:
    """Current kill-switch state (defaults to released)."""
    row = db.scalar(select(SystemSetting).where(SystemSetting.key == KILL_SWITCH_KEY))
    if row is None:
        return {"engaged": False, "reason": "", "updated_at": None}
    return {
        "engaged": bool(row.value.get("engaged", False)),
        "reason": str(row.value.get("reason", "")),
        "updated_at": row.value.get("updated_at"),
    }


def set_kill_switch(
    db: Session,
    *,
    engaged: bool,
    reason: str,
    actor: UUID | None,
) -> dict[str, Any]:
    """Engage or release the global stop. Audited and committed."""
    row = db.scalar(select(SystemSetting).where(SystemSetting.key == KILL_SWITCH_KEY))
    value = {"engaged": engaged, "reason": reason, "updated_at": utcnow().isoformat()}
    if row is None:
        row = SystemSetting(key=KILL_SWITCH_KEY, value=value, updated_by=actor)
        db.add(row)
    else:
        row.value = value
        row.updated_by = actor
    record_audit(
        db,
        actor=str(actor) if actor else "system",
        action="kill_switch.engaged" if engaged else "kill_switch.released",
        entity_type="system_setting",
        entity_id=KILL_SWITCH_KEY,
        details={"engaged": engaged, "reason": reason},
    )
    db.commit()
    return get_kill_switch(db)


def ensure_running(db: Session) -> None:
    """Raise :class:`KillSwitchEngaged` if the global stop is on."""
    state = get_kill_switch(db)
    if state["engaged"]:
        raise KillSwitchEngaged(state["reason"])
