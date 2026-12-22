"""Budget precedence, enforcement and API tests."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.services.budgets import BudgetExceeded, budget_status, enforce_budget
from shared.costs import log_cost
from shared.db.models import BudgetLimit, BudgetScope, Channel, Job


def add_global_limit(db: Session, amount: str = "10") -> BudgetLimit:
    limit = BudgetLimit(
        scope_type=BudgetScope.GLOBAL, scope_id="global", daily_limit=Decimal(amount)
    )
    db.add(limit)
    db.commit()
    return limit


def test_budget_levels_and_hard_stop(db: Session) -> None:
    add_global_limit(db, "10")
    log_cost(db, agent="creator", provider="mock", amount="8")
    db.commit()
    status = budget_status(db, agent="creator")
    assert status.level == "warning"
    assert status.allowed
    assert status.ratio == pytest.approx(0.8, abs=0.001)

    log_cost(db, agent="creator", provider="mock", amount="2")
    db.commit()
    status = budget_status(db, agent="creator")
    assert status.level == "exceeded"
    assert not status.allowed
    with pytest.raises(BudgetExceeded):
        enforce_budget(db, agent="creator")


def test_most_specific_limit_wins(db: Session, channel: Channel) -> None:
    db.add(BudgetLimit(scope_type=BudgetScope.GLOBAL, scope_id="global", daily_limit=Decimal("100")))
    db.add(BudgetLimit(scope_type=BudgetScope.AGENT, scope_id="creator", daily_limit=Decimal("5")))
    db.add(
        BudgetLimit(
            scope_type=BudgetScope.CHANNEL,
            scope_id=str(channel.id),
            daily_limit=Decimal("2"),
        )
    )
    db.commit()
    assert budget_status(db, agent="creator").limit == Decimal("5")
    assert budget_status(db, agent="creator", channel_id=channel.id).limit == Decimal("2")


def test_no_limit_means_unlimited(db: Session) -> None:
    status = budget_status(db, agent="creator")
    assert status.level == "unlimited"
    assert status.allowed


def test_channel_spend_joins_jobs(db: Session, channel: Channel) -> None:
    job = Job(
        channel_id=channel.id,
        status="CREATING",
        idempotency_key=str(uuid4()),
    )
    db.add(job)
    db.commit()
    log_cost(db, agent="creator", provider="mock", amount="3", job_id=job.id)
    db.commit()
    assert budget_status(db, channel_id=channel.id).spent == Decimal("3")


def test_budget_api(
    client: TestClient, owner_headers: dict[str, str], reviewer_headers: dict[str, str]
) -> None:
    created = client.put(
        "/api/v1/budgets",
        headers=owner_headers,
        json={
            "scope_type": "global",
            "scope_id": "global",
            "daily_limit": "25.50",
            "warn_ratio": 0.8,
            "hard_stop": True,
        },
    )
    assert created.status_code == 200
    assert float(created.json()["daily_limit"]) == 25.5

    listed = client.get("/api/v1/budgets", headers=owner_headers)
    assert len(listed.json()) == 1

    status = client.get("/api/v1/budgets/status", headers=reviewer_headers)
    assert status.status_code == 200
    assert status.json()["level"] == "ok"

    forbidden = client.put(
        "/api/v1/budgets",
        headers=reviewer_headers,
        json={"scope_type": "global", "scope_id": "global", "daily_limit": "1"},
    )
    assert forbidden.status_code == 403

    deleted = client.delete("/api/v1/budgets/global/global", headers=owner_headers)
    assert deleted.status_code == 204


def test_budget_api_validation(client: TestClient, owner_headers: dict[str, str]) -> None:
    bad_agent = client.put(
        "/api/v1/budgets",
        headers=owner_headers,
        json={"scope_type": "agent", "scope_id": "wizard", "daily_limit": "5"},
    )
    assert bad_agent.status_code == 400

    bad_global = client.put(
        "/api/v1/budgets",
        headers=owner_headers,
        json={"scope_type": "global", "scope_id": "everything", "daily_limit": "5"},
    )
    assert bad_global.status_code == 400
