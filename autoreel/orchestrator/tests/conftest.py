"""Fixtures: an in-memory SQLite database, a FastAPI client and seeded users."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from shared.auth import hash_password
from shared.db.base import Base
from shared.db.models import Channel, User, UserRole
from shared.db.session import make_engine, make_session_factory


@pytest.fixture()
def engine() -> Iterator[Engine]:
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    yield engine
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture()
def session_factory(engine: Engine) -> sessionmaker[Session]:
    return make_session_factory(engine)


@pytest.fixture()
def db(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    session = session_factory()
    yield session
    session.close()


@pytest.fixture()
def app(engine: Engine, session_factory: sessionmaker[Session]):
    from app.db import get_db
    from app.main import app as fastapi_app

    def override_get_db() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    fastapi_app.dependency_overrides[get_db] = override_get_db
    yield fastapi_app
    fastapi_app.dependency_overrides.clear()


@pytest.fixture()
def client(app) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def _create_user(db: Session, email: str, password: str, role: UserRole) -> User:
    user = User(email=email, password_hash=hash_password(password), role=role)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@pytest.fixture()
def owner(db: Session) -> User:
    return _create_user(db, "owner@test.local", "owner-password", UserRole.OWNER)


@pytest.fixture()
def reviewer(db: Session) -> User:
    return _create_user(db, "reviewer@test.local", "reviewer-password", UserRole.REVIEWER)


@pytest.fixture()
def channel(db: Session) -> Channel:
    channel = Channel(
        name="Test Channel",
        niche="mysteries",
        audience="curious viewers",
        tone="calm",
        language="en",
    )
    db.add(channel)
    db.commit()
    db.refresh(channel)
    return channel


def login(client: TestClient, email: str, password: str) -> str:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def owner_headers(client: TestClient, owner: User) -> dict[str, str]:
    return auth_headers(login(client, owner.email, "owner-password"))


@pytest.fixture()
def reviewer_headers(client: TestClient, reviewer: User) -> dict[str, str]:
    return auth_headers(login(client, reviewer.email, "reviewer-password"))
