"""Agent runtime: optional JWT gate on internal service APIs."""

from __future__ import annotations

from fastapi.testclient import TestClient

from shared.auth import create_access_token
from shared.config import get_settings
from shared.runtime import create_service_app


def test_service_auth_middleware(monkeypatch) -> None:
    monkeypatch.setenv("REQUIRE_SERVICE_AUTH", "true")
    get_settings.cache_clear()
    try:
        client = TestClient(create_service_app("auth-test"))

        assert client.get("/healthz").status_code == 200
        assert client.get("/private").status_code == 401
        assert (
            client.get("/private", headers={"Authorization": "Bearer garbage"}).status_code
            == 401
        )

        token = create_access_token(
            subject="user-1", role="owner", secret=get_settings().jwt_secret
        )
        # No route exists, but 404 proves the middleware accepted the token.
        assert (
            client.get(
                "/private", headers={"Authorization": f"Bearer {token}"}
            ).status_code
            == 404
        )
    finally:
        get_settings.cache_clear()
