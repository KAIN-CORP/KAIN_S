"""Audit trail helper (same ``audit_log`` table the Orchestrator reads)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from shared.db.models import AuditLog


def record_audit(
    db: Session,
    *,
    actor: str,
    action: str,
    entity_type: str,
    entity_id: object,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Stage one audit row on the session (committed by the caller)."""
    row = AuditLog(
        actor=actor,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id),
        details=details or {},
    )
    db.add(row)
    return row
