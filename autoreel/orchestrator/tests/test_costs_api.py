"""Cost reporting tests."""

from __future__ import annotations

from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from shared.costs import log_cost


def test_cost_summary(
    client: TestClient, owner_headers: dict[str, str], db: Session
) -> None:
    log_cost(db, agent="creator", provider="mock", amount="0.25", description="script")
    log_cost(db, agent="creator", provider="mock", amount=Decimal("0.50"), description="voice")
    log_cost(db, agent="tester", provider="mock", amount=1.5, description="vision")
    db.commit()

    response = client.get("/api/v1/costs", headers=owner_headers)
    assert response.status_code == 200
    body = response.json()
    assert float(body["total_amount"]) == 2.25
    assert float(body["by_agent"]["creator"]) == 0.75
    assert len(body["items"]) == 3

    filtered = client.get("/api/v1/costs?agent=tester", headers=owner_headers)
    assert filtered.status_code == 200
    assert float(filtered.json()["total_amount"]) == 1.5
    assert len(filtered.json()["items"]) == 1


def test_costs_require_authentication(client: TestClient) -> None:
    assert client.get("/api/v1/costs").status_code == 401
