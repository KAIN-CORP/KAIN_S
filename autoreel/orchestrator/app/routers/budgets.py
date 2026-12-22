"""Daily budget limits and live status."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.constants import AGENTS
from app.db import get_db
from app.deps import get_current_user, require_owner
from app.schemas import BudgetLimitOut, BudgetLimitUpsert, BudgetStatusOut
from app.services.audit import record_audit
from app.services.budgets import budget_status
from shared.db.models import BudgetLimit, BudgetScope, Channel, User

router = APIRouter(prefix="/api/v1/budgets", tags=["budgets"])


@router.get("", response_model=list[BudgetLimitOut])
def list_limits(
    db: Session = Depends(get_db), _owner: User = Depends(require_owner)
) -> list[BudgetLimit]:
    """All configured daily caps."""
    return list(
        db.scalars(select(BudgetLimit).order_by(BudgetLimit.scope_type, BudgetLimit.scope_id))
    )


@router.get("/status", response_model=BudgetStatusOut)
def read_status(
    agent: str | None = Query(default=None),
    channel_id: UUID | None = Query(default=None),
    estimated_cost: Decimal = Query(default=Decimal("0"), ge=0),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> BudgetStatusOut:
    """Spend today vs the most specific active limit."""
    result = budget_status(
        db, agent=agent, channel_id=channel_id, estimated_cost=estimated_cost
    )
    return BudgetStatusOut(
        scope_type=result.scope_type,
        scope_id=result.scope_id,
        spent=result.spent,
        limit=result.limit,
        ratio=result.ratio,
        level=result.level,
        allowed=result.allowed,
    )


@router.put("", response_model=BudgetLimitOut)
def upsert_limit(
    payload: BudgetLimitUpsert,
    db: Session = Depends(get_db),
    owner: User = Depends(require_owner),
) -> BudgetLimit:
    """Create or replace a limit for a scope."""
    if payload.scope_type is BudgetScope.GLOBAL and payload.scope_id != "global":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Global scope_id must be 'global'"
        )
    if payload.scope_type is BudgetScope.AGENT and payload.scope_id not in AGENTS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown agent scope"
        )
    if payload.scope_type is BudgetScope.CHANNEL:
        try:
            channel_id = UUID(payload.scope_id)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="Channel scope_id must be a UUID"
            ) from exc
        if db.get(Channel, channel_id) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found"
            )

    limit = db.scalar(
        select(BudgetLimit).where(
            BudgetLimit.scope_type == payload.scope_type,
            BudgetLimit.scope_id == payload.scope_id,
        )
    )
    if limit is None:
        limit = BudgetLimit(scope_type=payload.scope_type, scope_id=payload.scope_id)
        db.add(limit)
    limit.daily_limit = payload.daily_limit
    limit.warn_ratio = payload.warn_ratio
    limit.hard_stop = payload.hard_stop
    limit.is_active = True
    db.flush()

    record_audit(
        db,
        actor=str(owner.id),
        action="budget_limit.upserted",
        entity_type="budget_limit",
        entity_id=limit.id,
        details={
            "scope_type": payload.scope_type.value,
            "scope_id": payload.scope_id,
            "daily_limit": str(payload.daily_limit),
            "hard_stop": payload.hard_stop,
        },
    )
    db.commit()
    db.refresh(limit)
    return limit


@router.delete("/{scope_type}/{scope_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_limit(
    scope_type: BudgetScope,
    scope_id: str,
    db: Session = Depends(get_db),
    owner: User = Depends(require_owner),
) -> None:
    """Remove a limit (spend falls back to the next broader scope)."""
    limit = db.scalar(
        select(BudgetLimit).where(
            BudgetLimit.scope_type == scope_type, BudgetLimit.scope_id == scope_id
        )
    )
    if limit is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Budget limit not found")
    db.delete(limit)
    record_audit(
        db,
        actor=str(owner.id),
        action="budget_limit.deleted",
        entity_type="budget_limit",
        entity_id=limit.id,
        details={"scope_type": scope_type.value, "scope_id": scope_id},
    )
    db.commit()
