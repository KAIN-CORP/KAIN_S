"""Hermetic fixtures: SQLite in-memory, local handoff storage, mock providers.

No network, no Redis, no FFmpeg and no real API keys are needed. The repository
root is added to ``sys.path`` so ``shared`` is importable when pytest runs from
``creator/`` with ``pythonpath = .``.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# Must happen before shared.config is imported anywhere.
os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("AUTOREEL_ENV", "dev")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from shared.db.base import Base
from shared.db.models import BriefRecord, BriefStatus, Channel, Job
from shared.db.session import make_engine, make_session_factory
from shared.handoff import brief_key, write_model
from shared.providers.mock import MockImage, MockLLM, MockTTS, MockVideo
from shared.schemas import Brief, KeyFact
from shared.schemas.common import ClaimConfidence, VideoFormat
from shared.state_machine import JobState
from shared.storage import LocalStorage

from app.channel import channel_settings
from app.config import CreatorSettings
from app.pipeline.assemble import MockAssembler
from app.pipeline.captions import MockCaptioner
from app.pipeline.production import Production
from app.providers import ProviderSet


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
def work_root(tmp_path: Path) -> Path:
    return tmp_path / "work"


@pytest.fixture()
def creator_settings(work_root: Path) -> CreatorSettings:
    return CreatorSettings(work_dir=str(work_root), assembler="mock", captions="mock")


@pytest.fixture()
def channel(db: Session) -> Channel:
    channel = Channel(
        name="Test Channel",
        niche="mysteries",
        audience="curious viewers",
        tone="calm",
        language="en",
        voice={"voice_id": "test-voice"},
        brand_kit={"primary_color": "#ff0055", "font": "Inter"},
        platform_targets=["youtube"],
    )
    db.add(channel)
    db.commit()
    db.refresh(channel)
    return channel


@pytest.fixture()
def brief_factory(channel: Channel):
    def _make(
        video_format: VideoFormat = VideoFormat.SHORT,
        target_length: int = 45,
        **overrides,
    ) -> Brief:
        payload = {
            "brief_id": uuid4(),
            "channel_id": channel.id,
            "format": video_format,
            "topic": "The Lost Colony of Roanoke",
            "angle": "What really happened to the 115 settlers",
            "hook": "115 people vanished. Here is the evidence.",
            "key_facts": [
                KeyFact(
                    claim="The colony was founded in 1587 by John White.",
                    sources=["https://example.org/roanoke-a", "https://example.org/roanoke-b"],
                    confidence=ClaimConfidence.CONFIRMED,
                ),
                KeyFact(
                    claim="The word CROATOAN was carved on a post.",
                    confidence=ClaimConfidence.UNCONFIRMED,
                ),
            ],
            "tone": "calm",
            "target_length": target_length,
            "visual_suggestions": ["misty forest", "old map"],
            "keywords": ["history", "mystery"],
            "hashtags": ["#history", "#mystery"],
            "risk_notes": [],
            "trend_score": 55.0,
            "deadline": datetime.now(timezone.utc) + timedelta(days=2),
        }
        payload.update(overrides)
        return Brief(**payload)

    return _make


@pytest.fixture()
def brief(brief_factory) -> Brief:
    return brief_factory()


@pytest.fixture()
def store_brief(db: Session, storage: LocalStorage):
    def _store(brief: Brief) -> Brief:
        write_model(storage, brief_key(brief.brief_id), brief)
        db.add(
            BriefRecord(
                id=brief.brief_id,
                channel_id=brief.channel_id,
                payload=brief.model_dump(mode="json"),
                status=BriefStatus.READY,
            )
        )
        db.commit()
        return brief

    return _store


@pytest.fixture()
def stored_brief(store_brief, brief: Brief) -> Brief:
    return store_brief(brief)


@pytest.fixture()
def job_factory(db: Session, channel: Channel):
    def _make(
        brief: Brief,
        status: JobState = JobState.CREATING,
        retry_count: int = 0,
    ) -> Job:
        job = Job(
            channel_id=channel.id,
            brief_id=brief.brief_id,
            status=status,
            retry_count=retry_count,
            idempotency_key=f"job-{uuid4()}",
            payload={"topic": brief.topic},
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        return job

    return _make


@pytest.fixture()
def job(job_factory, stored_brief: Brief) -> Job:
    return job_factory(stored_brief)


@pytest.fixture()
def provider_factory():
    def _make(responses: list[str] | None = None) -> ProviderSet:
        return ProviderSet(
            llm=MockLLM(responses=responses),
            tts=MockTTS(),
            video=MockVideo(),
            image=MockImage(),
        )

    return _make


@pytest.fixture()
def providers(provider_factory) -> ProviderSet:
    return provider_factory()


@pytest.fixture()
def production_factory(
    db: Session,
    channel: Channel,
    storage: LocalStorage,
    creator_settings: CreatorSettings,
    provider_factory,
):
    def _make(
        job: Job,
        brief: Brief,
        providers: ProviderSet | None = None,
        assembler=None,
        captioner=None,
    ) -> Production:
        return Production(
            db=db,
            job=job,
            brief=brief,
            channel=channel_settings(channel),
            storage=storage,
            settings=creator_settings,
            providers=providers or provider_factory(),
            assembler=assembler or MockAssembler(),
            captioner=captioner or MockCaptioner(),
        )

    return _make


@pytest.fixture()
def app(engine: Engine, session_factory: sessionmaker[Session], storage, creator_settings):
    from app.db import get_db
    from app.deps import get_creator_config, get_handoff_storage
    from app.main import app as fastapi_app

    def override_get_db() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    fastapi_app.dependency_overrides[get_db] = override_get_db
    fastapi_app.dependency_overrides[get_handoff_storage] = lambda: storage
    fastapi_app.dependency_overrides[get_creator_config] = lambda: creator_settings
    yield fastapi_app
    fastapi_app.dependency_overrides.clear()


@pytest.fixture()
def client(app) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client
