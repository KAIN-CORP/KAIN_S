"""Fixtures: in-memory SQLite, temp handoff storage and an API client."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import TesterSettings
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
def storage(tmp_path: Path) -> LocalStorage:
    return LocalStorage(tmp_path / "handoff")


@pytest.fixture()
def settings() -> TesterSettings:
    return TesterSettings()


@pytest.fixture()
def channel(db: Session) -> Channel:
    channel = Channel(
        name="Test Channel",
        niche="history",
        audience="curious viewers",
        tone="calm",
        language="en",
    )
    db.add(channel)
    db.commit()
    db.refresh(channel)
    return channel


@pytest.fixture()
def app(
    session_factory: sessionmaker[Session],
    storage: LocalStorage,
    settings: TesterSettings,
):
    from app.db import get_db
    from app.deps import get_storage, get_tester_settings
    from app.main import app as fastapi_app

    def override_get_db() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    fastapi_app.dependency_overrides[get_db] = override_get_db
    fastapi_app.dependency_overrides[get_storage] = lambda: storage
    fastapi_app.dependency_overrides[get_tester_settings] = lambda: settings
    yield fastapi_app
    fastapi_app.dependency_overrides.clear()


@pytest.fixture()
def client(app) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client
