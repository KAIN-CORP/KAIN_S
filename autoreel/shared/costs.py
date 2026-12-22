"""Cost accounting helper used by every agent."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from shared.db.models import CostLog


def log_cost(
    db: Session,
    *,
    agent: str,
    provider: str,
    amount: Decimal | str | float | int,
    job_id: UUID | None = None,
    description: str = "",
    currency: str = "USD",
) -> CostLog:
    """Stage a cost entry on the session (the caller commits).

    ``amount`` is converted through ``str`` so floats cannot introduce binary
    rounding noise into the ``Numeric(12, 6)`` column.
    """
    entry = CostLog(
        job_id=job_id,
        agent=agent,
        provider=provider,
        amount=Decimal(str(amount)),
        currency=currency,
        description=description,
    )
    db.add(entry)
    return entry
