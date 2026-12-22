"""Alert feed and acknowledgement."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.schemas import AlertOut
from app.services.audit import record_audit
from shared.db.base import utcnow
from shared.db.models import AlertEvent, User

router = APIRouter(prefix="/api/v1/alerts", tags=["alerts"])


@router.get("", response_model=list[AlertOut])
def list_alerts(
    unacknowledged_only: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> list[AlertEvent]:
    """Newest alerts first."""
    stmt = select(AlertEvent).order_by(AlertEvent.created_at.desc()).limit(limit)
    if unacknowledged_only:
        stmt = stmt.where(AlertEvent.acknowledged_at.is_(None))
    return list(db.scalars(stmt))


@router.post("/{alert_id}/acknowledge", response_model=AlertOut)
def acknowledge(
    alert_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> AlertEvent:
    """Mark an alert as seen (idempotent)."""
    alert = db.get(AlertEvent, alert_id)
    if alert is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")
    if alert.acknowledged_at is None:
        alert.acknowledged_at = utcnow()
        record_audit(
            db,
            actor=str(user.id),
            action="alert.acknowledged",
            entity_type="alert",
            entity_id=alert.id,
            details={"code": alert.code},
        )
        db.commit()
        db.refresh(alert)
    return alert
