"""Cost reporting for the dashboard."""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.schemas import CostOut, CostSummary
from shared.db.models import CostLog, User

router = APIRouter(prefix="/api/v1/costs", tags=["costs"])


@router.get("", response_model=CostSummary)
def list_costs(
    agent: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> CostSummary:
    """Totals per agent plus the most recent entries."""
    filters = [CostLog.agent == agent] if agent else []

    total = db.scalar(select(func.coalesce(func.sum(CostLog.amount), 0)).where(*filters))
    by_agent_rows = db.execute(
        select(CostLog.agent, func.sum(CostLog.amount)).where(*filters).group_by(CostLog.agent)
    ).all()
    items = db.scalars(
        select(CostLog).where(*filters).order_by(CostLog.created_at.desc()).limit(limit)
    )

    return CostSummary(
        items=[CostOut.model_validate(item) for item in items],
        total_amount=Decimal(str(total or 0)),
        by_agent={name: Decimal(str(amount)) for name, amount in by_agent_rows},
    )
