"""Shared fixtures: in-memory SQLite, handoff storage, mock driver and runtime."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from shared.db.base import Base
from shared.db.models import Channel, Job
from shared.db.session import make_engine, make_session_factory
from shared.handoff import READY, job_key, write_model
from shared.providers.mock import MockVision
from shared.schemas.common import ManifestStatus, Platform, VideoFormat
from shared.schemas.manifest import Manifest
from shared.state_machine import JobState, make_idempotency_key
from shared.storage import LocalStorage

from app.alerts import Alert
from app.browser.base import MockBrowserDriver
from app.config import PublisherSettings
from app.flows.youtube import REQUIRED_SELECTORS as YOUTUBE_SELECTORS
from app.flows.youtube import STUDIO_URL
from app.runtime import PublisherRuntime


# -- database ---------------------------------------------------------------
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
def channel(db: Session) -> Channel:
    channel = Channel(
        name="Test Channel", niche="mysteries", audience="curious", daily_quota=3
    )
    db.add(channel)
    db.commit()
    db.refresh(channel)
    return channel


def make_job(db: Session, channel: Channel, *, status: JobState = JobState.SCHEDULED) -> Job:
    job = Job(
        channel_id=channel.id,
        status=status,
        idempotency_key=make_idempotency_key("job", channel.id, status.value, uuid4()),
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


@pytest.fixture()
def job(db: Session, channel: Channel) -> Job:
    return make_job(db, channel)


# -- handoff storage --------------------------------------------------------
@pytest.fixture()
def storage(tmp_path: Path) -> LocalStorage:
    return LocalStorage(tmp_path / "handoff")


def write_ready_manifest(
    storage: LocalStorage,
    job: Job,
    *,
    status: ManifestStatus = ManifestStatus.APPROVED,
    platform: Platform = Platform.YOUTUBE,
    scheduled_at: datetime | None = None,
    with_media: bool = True,
    **overrides,
) -> Manifest:
    payload = {
        "job_id": job.id,
        "channel_id": job.channel_id,
        "platform": platform,
        "format": VideoFormat.SHORT,
        "title": "Test video title",
        "description": "Test description",
        "hashtags": ["#test", "#shorts"],
        "scheduled_at": scheduled_at
        or datetime.now(timezone.utc) - timedelta(minutes=5),
        "status": status,
    }
    payload.update(overrides)
    manifest = Manifest(**payload)
    write_model(storage, job_key(READY, job.id, "manifest.json"), manifest)
    if with_media:
        storage.write_bytes(job_key(READY, job.id, "video.mp4"), b"fake-video")
        storage.write_bytes(job_key(READY, job.id, "thumbnail.jpg"), b"fake-thumb")
    return manifest


@pytest.fixture()
def manifest(job: Job) -> Manifest:
    return Manifest(
        job_id=job.id,
        channel_id=job.channel_id,
        platform=Platform.YOUTUBE,
        format=VideoFormat.SHORT,
        title="Test video title",
        description="Test description",
        hashtags=["#test", "#shorts"],
        scheduled_at=datetime.now(timezone.utc) - timedelta(minutes=5),
        status=ManifestStatus.APPROVED,
    )


# -- publisher settings / runtime ------------------------------------------
@pytest.fixture()
def publisher_settings(tmp_path: Path) -> PublisherSettings:
    return PublisherSettings(
        browser="mock",
        profiles_dir=tmp_path / "profiles",
        screenshots_dir=tmp_path / "screenshots",
        daily_post_cap=3,
        min_gap_minutes=30,
        max_actions=10,
        job_timeout_seconds=60,
    )


class ScriptedVision(MockVision):
    """MockVision returning scripted answers, one per analyze() call."""

    def __init__(self, answers: list[str | dict]) -> None:
        super().__init__()
        self._answers = list(answers)
        self.prompts: list[str] = []

    async def analyze(self, image_path: str, prompt: str) -> str:
        self.prompts.append(prompt)
        if not self._answers:
            raise AssertionError("ScriptedVision ran out of answers")
        answer = self._answers.pop(0)
        return answer if isinstance(answer, str) else json.dumps(answer)


class RecordingAlerter:
    """Alerter stand-in that records alerts instead of sending them."""

    def __init__(self) -> None:
        self.alerts: list[Alert] = []

    def send(self, alert: Alert) -> bool:
        self.alerts.append(alert)
        return False


def youtube_driver(**kwargs) -> MockBrowserDriver:
    """Mock driver with every selector the YouTube flow touches."""
    kwargs.setdefault("start_url", STUDIO_URL)
    return MockBrowserDriver(pages={STUDIO_URL: set(YOUTUBE_SELECTORS)}, **kwargs)


def make_runtime(
    driver: MockBrowserDriver,
    *,
    vision: MockVision | None = None,
    alerter: RecordingAlerter | None = None,
) -> PublisherRuntime:
    return PublisherRuntime(
        driver_factory=lambda _account, _platform: driver,
        vision=vision or ScriptedVision([]),
        alerter=alerter or RecordingAlerter(),
    )


# -- FastAPI app ------------------------------------------------------------
@pytest.fixture()
def app(engine: Engine, session_factory: sessionmaker[Session], publisher_settings, storage):
    from app import api as api_module
    from app.db import get_db
    from app.main import app as fastapi_app

    def override_get_db() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    fastapi_app.dependency_overrides[get_db] = override_get_db
    fastapi_app.dependency_overrides[api_module.get_storage] = lambda: storage
    fastapi_app.dependency_overrides[api_module.get_config] = lambda: publisher_settings
    yield fastapi_app
    fastapi_app.dependency_overrides.clear()


@pytest.fixture()
def client(app) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client
