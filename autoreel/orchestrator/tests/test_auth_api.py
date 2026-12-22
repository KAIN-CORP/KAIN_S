"""API tests for login, identity and role gates."""

from __future__ import annotations

from fastapi.testclient import TestClient

from shared.db.models import User


def test_login_and_me(client: TestClient, owner: User) -> None:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": owner.email, "password": "owner-password"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] > 0
    assert body["user"]["role"] == "owner"

    me = client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"}
    )
    assert me.status_code == 200
    assert me.json()["email"] == owner.email


def test_login_is_case_insensitive_for_email(client: TestClient, owner: User) -> None:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": owner.email.upper(), "password": "owner-password"},
    )
    assert response.status_code == 200


def test_login_wrong_password(client: TestClient, owner: User) -> None:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": owner.email, "password": "wrong-password"},
    )
    assert response.status_code == 401


def test_login_unknown_email(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@test.local", "password": "whatever-password"},
    )
    assert response.status_code == 401


def test_me_requires_token(client: TestClient) -> None:
    assert client.get("/api/v1/auth/me").status_code == 401


def test_me_rejects_garbage_token(client: TestClient) -> None:
    response = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert response.status_code == 401


def test_reviewer_cannot_create_user(client: TestClient, reviewer_headers: dict[str, str]) -> None:
    response = client.post(
        "/api/v1/auth/users",
        headers=reviewer_headers,
        json={"email": "new@test.local", "password": "new-password", "role": "reviewer"},
    )
    assert response.status_code == 403


def test_owner_creates_user_who_can_log_in(client: TestClient, owner_headers: dict[str, str]) -> None:
    created = client.post(
        "/api/v1/auth/users",
        headers=owner_headers,
        json={"email": "Second@test.local", "password": "second-password", "role": "reviewer"},
    )
    assert created.status_code == 201
    assert created.json()["email"] == "second@test.local"

    login = client.post(
        "/api/v1/auth/login",
        json={"email": "second@test.local", "password": "second-password"},
    )
    assert login.status_code == 200


def test_duplicate_email_conflict(client: TestClient, owner_headers: dict[str, str], owner: User) -> None:
    response = client.post(
        "/api/v1/auth/users",
        headers=owner_headers,
        json={"email": owner.email, "password": "another-password"},
    )
    assert response.status_code == 409


def test_change_own_password(client: TestClient, owner_headers: dict[str, str], owner: User) -> None:
    wrong = client.post(
        "/api/v1/auth/change-password",
        headers=owner_headers,
        json={"current_password": "not-my-password", "new_password": "brand-new-password"},
    )
    assert wrong.status_code == 400

    changed = client.post(
        "/api/v1/auth/change-password",
        headers=owner_headers,
        json={"current_password": "owner-password", "new_password": "brand-new-password"},
    )
    assert changed.status_code == 204

    old_login = client.post(
        "/api/v1/auth/login", json={"email": owner.email, "password": "owner-password"}
    )
    assert old_login.status_code == 401
    new_login = client.post(
        "/api/v1/auth/login", json={"email": owner.email, "password": "brand-new-password"}
    )
    assert new_login.status_code == 200


def test_owner_resets_another_password(
    client: TestClient,
    owner_headers: dict[str, str],
    reviewer_headers: dict[str, str],
    reviewer: User,
) -> None:
    forbidden = client.post(
        f"/api/v1/auth/users/{reviewer.id}/password",
        headers=reviewer_headers,
        json={"new_password": "reviewer-new-password"},
    )
    assert forbidden.status_code == 403

    reset = client.post(
        f"/api/v1/auth/users/{reviewer.id}/password",
        headers=owner_headers,
        json={"new_password": "reviewer-new-password"},
    )
    assert reset.status_code == 204

    login = client.post(
        "/api/v1/auth/login",
        json={"email": reviewer.email, "password": "reviewer-new-password"},
    )
    assert login.status_code == 200
