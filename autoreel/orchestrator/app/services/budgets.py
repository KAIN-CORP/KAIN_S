"""Daily budget enforcement (global -> agent -> channel precedence)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from shared.db.base import utcnow
from shared.db.models import BudgetLimit, BudgetScope, CostLog, Job


class BudgetExceeded(Exception):
    """Raised when a hard-stop budget is exhausted."""

    def __init__(self, status: "BudgetStatus") -> None:
        self.status = status
        super().__init__(
            f"Daily budget exceeded for {status.scope_type}:{status.scope_id} "
            f"({status.spent} / {status.limit})"
        )


@dataclass(frozen=True, slots=True)
class BudgetStatus:
    scope_type: str | None
    scope_id: str | None
    spent: Decimal
    limit: Decimal | None
    ratio: float
    level: str  # unlimited | ok | warning | exceeded
    allowed: bool


def day_start(now: datetime | None = None) -> datetime:
    """Midnight UTC of the current day."""
    current = now or utcnow()
    return datetime.combine(current.astimezone(timezone.utc).date(), time.min, tzinfo=timezone.utc)


def resolve_limit(
    db: Session, *, agent: str | None = None, channel_id: UUID | None = None
) -> BudgetLimit | None:
    """Most specific active limit: channel, then agent, then global."""
    candidates: list[tuple[BudgetScope, str]] = []
    if channel_id is not None:
        candidates.append((BudgetScope.CHANNEL, str(channel_id)))
    if agent:
        candidates.append((BudgetScope.AGENT, agent))
    candidates.append((BudgetScope.GLOBAL, "global"))
    for scope_type, scope_id in candidates:
        limit = db.scalar(
            select(BudgetLimit).where(
                BudgetLimit.scope_type == scope_type,
                BudgetLimit.scope_id == scope_id,
                BudgetLimit.is_active.is_(True),
            )
        )
        if limit is not None:
            return limit
    return None


def spent_today(
    db: Session,
    *,
    agent: str | None = None,
    channel_id: UUID | None = None,
    now: datetime | None = None,
) -> Decimal:
    stmt = select(func.coalesce(func.sum(CostLog.amount), 0)).where(
        CostLog.created_at >= day_start(now)
    )
    if channel_id is not None:
        stmt = stmt.join(Job, CostLog.job_id == Job.id).where(Job.channel_id == channel_id)
    if agent:
        stmt = stmt.where(CostLog.agent == agent)
    return Decimal(str(db.scalar(stmt) or 0))


def budget_status(
    db: Session,
    *,
    agent: str | None = None,
    channel_id: UUID | None = None,
    estimated_cost: Decimal | int | float | str = 0,
    now: datetime | None = None,
) -> BudgetStatus:
    """Evaluate the applicable daily cap including an optional estimate.

    Spend is measured at the scope of the limit that applies: a channel cap
    counts that channel's jobs, an agent cap counts that agent everywhere, and
    a global cap counts everything. This prevents an agent-level cap from being
    silently under-counted just because a channel was supplied.
    """
    limit = resolve_limit(db, agent=agent, channel_id=channel_id)
    if limit is None:
        spent = spent_today(db, agent=agent, channel_id=channel_id, now=now)
        return BudgetStatus(None, None, spent, None, 0.0, "unlimited", True)

    if limit.scope_type is BudgetScope.CHANNEL:
        spent = spent_today(db, channel_id=UUID(limit.scope_id), now=now)
    elif limit.scope_type is BudgetScope.AGENT:
        spent = spent_today(db, agent=limit.scope_id, now=now)
    else:
        spent = spent_today(db, now=now)

    projected = spent + Decimal(str(estimated_cost))
    ratio = float(projected / limit.daily_limit) if limit.daily_limit > 0 else 1.0
    if ratio >= 1:
        level = "exceeded"
    elif ratio >= limit.warn_ratio:
        level = "warning"
    else:
        level = "ok"
    allowed = not (limit.hard_stop and ratio >= 1)
    return BudgetStatus(
        limit.scope_type.value, limit.scope_id, spent, limit.daily_limit, ratio, level, allowed
    )


def enforce_budget(
    db: Session,
    *,
    agent: str,
    channel_id: UUID | None = None,
    estimated_cost: Decimal | int | float | str = 0,
) -> BudgetStatus:
    """Return the status or raise :class:`BudgetExceeded` on a hard stop."""
    status = budget_status(
        db, agent=agent, channel_id=channel_id, estimated_cost=estimated_cost
    )
    if not status.allowed:
        raise BudgetExceeded(status)
    return status


def evaluate_limit(
    db: Session, limit: BudgetLimit, *, now: datetime | None = None
) -> BudgetStatus:
    """Evaluate one specific limit (used by the periodic budget checker)."""
    agent = limit.scope_id if limit.scope_type is BudgetScope.AGENT else None
    channel_id = (
        UUID(limit.scope_id) if limit.scope_type is BudgetScope.CHANNEL else None
    )
    spent = spent_today(db, agent=agent, channel_id=channel_id, now=now)
    ratio = float(spent / limit.daily_limit) if limit.daily_limit > 0 else 1.0
    if ratio >= 1:
        level = "exceeded"
    elif ratio >= limit.warn_ratio:
        level = "warning"
    else:
        level = "ok"
    return BudgetStatus(
        scope_type=limit.scope_type.value,
        scope_id=limit.scope_id,
        spent=spent,
        limit=limit.daily_limit,
        ratio=ratio,
        level=level,
        allowed=not (limit.hard_stop and ratio >= 1),
    )
