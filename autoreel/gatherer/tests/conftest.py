"""Fixtures: in-memory SQLite, FastAPI client, channel, storage and clock."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import GathererSettings
from shared.db.base import Base
from shared.db.models import Channel
from shared.db.session import make_engine, make_session_factory
from shared.storage import LocalStorage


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


@pytest.fixture()
def storage(tmp_path) -> LocalStorage:
    return LocalStorage(tmp_path / "handoff")


@pytest.fixture()
def channel(db: Session) -> Channel:
    channel = Channel(
        name="Mystery Desk",
        niche="mysteries",
        audience="curious viewers",
        tone="calm",
        daily_quota=3,
        posting_schedule={"format": "short"},
        banned_topics=[],
    )
    db.add(channel)
    db.commit()
    db.refresh(channel)
    return channel


@pytest.fixture()
def now() -> datetime:
    return datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)


@pytest.fixture()
def settings() -> GathererSettings:
    return GathererSettings(dedupe_threshold=0.85)
