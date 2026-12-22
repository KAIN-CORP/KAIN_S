"""Provider resolution from DB routing + vault/environment keys."""

from __future__ import annotations

import base64
import os

import pytest
from sqlalchemy.orm import Session

from shared.config import Settings, get_settings
from shared.db.base import Base
from shared.db.models import AgentProviderConfig
from shared.db.session import make_engine, make_session_factory
from shared.providers.base import ProviderCapability
from shared.providers.factory import resolve_agent_providers
from shared.providers.mock import MockLLM
from shared.vault import upsert_secret


@pytest.fixture()
def db() -> Session:
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = make_session_factory(engine)()
    yield session
    session.close()
    engine.dispose()


def _vault_settings() -> Settings:
    return get_settings().model_copy(
        update={"master_key": base64.b64encode(os.urandom(32)).decode()}
    )


def test_no_config_resolves_nothing(db: Session) -> None:
    providers = resolve_agent_providers(db, agent="gatherer", capability="llm")
    assert providers.primary is None
    assert providers.fallback is None


def test_config_and_vault_key_resolve_primary(db: Session) -> None:
    settings = _vault_settings()
    db.add(
        AgentProviderConfig(
            agent="gatherer",
            capability=ProviderCapability.LLM,
            primary_provider="mock",
            fallback_provider="mock",
            model="mock-model",
        )
    )
    upsert_secret(
        db,
        provider="mock",
        owner_agent="gatherer",
        plaintext="mock-key",
        master_key=base64.b64decode(settings.master_key),
    )
    db.commit()

    providers = resolve_agent_providers(
        db, agent="gatherer", capability="llm", settings=settings
    )
    assert isinstance(providers.primary, MockLLM)
    assert isinstance(providers.fallback, MockLLM)


def test_environment_key_is_used(db: Session, monkeypatch) -> None:
    monkeypatch.setenv("MOCK_API_KEY", "from-env")
    db.add(
        AgentProviderConfig(
            agent="tester",
            capability=ProviderCapability.LLM,
            primary_provider="mock",
        )
    )
    db.commit()

    providers = resolve_agent_providers(db, agent="tester", capability="llm")
    assert isinstance(providers.primary, MockLLM)
    assert providers.primary.api_key == "from-env"


def test_missing_key_still_builds_adapter(db: Session) -> None:
    # Mock providers do not need a key; real ones would fail validation later.
    db.add(
        AgentProviderConfig(
            agent="creator",
            capability=ProviderCapability.IMAGE,
            primary_provider="mock",
        )
    )
    db.commit()
    providers = resolve_agent_providers(db, agent="creator", capability="image")
    assert providers.primary is not None
