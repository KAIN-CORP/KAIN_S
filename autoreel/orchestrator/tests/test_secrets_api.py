"""API tests for the secrets vault and provider routing."""

from __future__ import annotations

import base64
import os

import pytest
from fastapi.testclient import TestClient

from shared.config import get_settings


@pytest.fixture()
def vault_settings(app):
    """Configure a random vault master key for the duration of a test."""
    settings = get_settings().model_copy(
        update={"master_key": base64.b64encode(os.urandom(32)).decode()}
    )
    app.dependency_overrides[get_settings] = lambda: settings
    return settings


def test_vault_not_configured_returns_503(
    client: TestClient, owner_headers: dict[str, str]
) -> None:
    response = client.put(
        "/api/v1/secrets/openai/creator",
        headers=owner_headers,
        json={"api_key": "sk-test"},
    )
    assert response.status_code == 503
    assert "AUTOREEL_MASTER_KEY" in response.json()["detail"]


def test_secret_lifecycle_never_returns_the_key(
    client: TestClient, owner_headers: dict[str, str], vault_settings
) -> None:
    stored = client.put(
        "/api/v1/secrets/openai/creator",
        headers=owner_headers,
        json={"api_key": "sk-super-secret-1234"},
    )
    assert stored.status_code == 200
    body = stored.json()
    assert body["provider"] == "openai"
    assert body["owner_agent"] == "creator"
    assert "sk-super-secret-1234" not in stored.text

    listing = client.get("/api/v1/secrets", headers=owner_headers)
    assert listing.status_code == 200
    assert len(listing.json()) == 1
    assert "sk-super-secret-1234" not in listing.text

    rotated = client.put(
        "/api/v1/secrets/openai/creator",
        headers=owner_headers,
        json={"api_key": "sk-new-5678"},
    )
    assert rotated.status_code == 200
    assert rotated.json()["rotated_at"] is not None

    deleted = client.delete("/api/v1/secrets/openai/creator", headers=owner_headers)
    assert deleted.status_code == 204
    assert client.get("/api/v1/secrets", headers=owner_headers).json() == []


def test_validate_secret_with_mock_provider(
    client: TestClient, owner_headers: dict[str, str], vault_settings
) -> None:
    client.put(
        "/api/v1/secrets/mock/creator",
        headers=owner_headers,
        json={"api_key": "mock-key"},
    )
    response = client.post(
        "/api/v1/secrets/mock/creator/validate?capability=llm", headers=owner_headers
    )
    assert response.status_code == 200
    assert response.json()["valid"] is True
    assert response.json()["error"] is None


def test_validate_unknown_provider(
    client: TestClient, owner_headers: dict[str, str], vault_settings
) -> None:
    client.put(
        "/api/v1/secrets/runway/creator",
        headers=owner_headers,
        json={"api_key": "rw-key"},
    )
    response = client.post(
        "/api/v1/secrets/runway/creator/validate?capability=video", headers=owner_headers
    )
    assert response.status_code == 400


def test_validate_missing_secret(
    client: TestClient, owner_headers: dict[str, str], vault_settings
) -> None:
    response = client.post(
        "/api/v1/secrets/mock/creator/validate?capability=llm", headers=owner_headers
    )
    assert response.status_code == 404


def test_secrets_are_owner_only(
    client: TestClient, reviewer_headers: dict[str, str]
) -> None:
    assert client.get("/api/v1/secrets", headers=reviewer_headers).status_code == 403
    assert (
        client.put(
            "/api/v1/secrets/openai/creator",
            headers=reviewer_headers,
            json={"api_key": "sk-test"},
        ).status_code
        == 403
    )


def test_provider_catalog_and_config(
    client: TestClient, owner_headers: dict[str, str]
) -> None:
    catalog = client.get("/api/v1/providers", headers=owner_headers)
    assert catalog.status_code == 200
    assert "mock" in catalog.json()["llm"]

    created = client.put(
        "/api/v1/providers/configs/creator/llm",
        headers=owner_headers,
        json={
            "primary_provider": "mock",
            "fallback_provider": "openai",
            "model": "gpt-4o-mini",
            "options": {"temperature": 0.5},
        },
    )
    assert created.status_code == 200
    assert created.json()["primary_provider"] == "mock"

    updated = client.put(
        "/api/v1/providers/configs/creator/llm",
        headers=owner_headers,
        json={"primary_provider": "openai", "fallback_provider": "mock"},
    )
    assert updated.status_code == 200
    assert updated.json()["id"] == created.json()["id"]
    assert len(client.get("/api/v1/providers/configs", headers=owner_headers).json()) == 1


def test_provider_config_validation(
    client: TestClient, owner_headers: dict[str, str]
) -> None:
    unknown_provider = client.put(
        "/api/v1/providers/configs/creator/llm",
        headers=owner_headers,
        json={"primary_provider": "nope"},
    )
    assert unknown_provider.status_code == 400

    same_fallback = client.put(
        "/api/v1/providers/configs/creator/llm",
        headers=owner_headers,
        json={"primary_provider": "mock", "fallback_provider": "mock"},
    )
    assert same_fallback.status_code == 400

    unknown_agent = client.put(
        "/api/v1/providers/configs/wizard/llm",
        headers=owner_headers,
        json={"primary_provider": "mock"},
    )
    assert unknown_agent.status_code == 400
