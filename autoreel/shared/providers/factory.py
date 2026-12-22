"""Resolve an agent's configured provider(s) from the DB, vault or environment.

Order for the API key: ``<PROVIDER>_API_KEY`` environment variable, then the
AES-GCM vault row for ``(provider, agent)``. If no adapter or key is available,
``None`` is returned so agents fall back to heuristics or mock providers.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from shared.config import Settings, get_settings
from shared.db.models import AgentProviderConfig
from shared.providers.base import Provider, ProviderCapability
from shared.providers.registry import UnknownProvider, build_provider
from shared.vault import (
    SecretNotFound,
    VaultNotConfigured,
    get_secret_plaintext,
    master_key_from_settings,
)


def load_api_key(
    db: Session,
    *,
    provider: str,
    owner_agent: str,
    settings: Settings | None = None,
) -> str | None:
    """Environment first, then the encrypted vault (master key required)."""
    env_value = os.environ.get(f"{provider.upper()}_API_KEY")
    if env_value:
        return env_value
    settings = settings or get_settings()
    try:
        master_key = master_key_from_settings(settings)
        return get_secret_plaintext(
            db, provider=provider, owner_agent=owner_agent, master_key=master_key
        )
    except (VaultNotConfigured, SecretNotFound):
        return None


@dataclass(frozen=True, slots=True)
class AgentProviders:
    """The primary and fallback adapter for one agent capability."""

    primary: Provider | None = None
    fallback: Provider | None = None


def _build(
    db: Session,
    name: str | None,
    capability: ProviderCapability,
    agent: str,
    settings: Settings | None,
    model: str = "",
) -> Provider | None:
    if not name:
        return None
    api_key = load_api_key(db, provider=name, owner_agent=agent, settings=settings)
    try:
        return build_provider(name, capability, api_key=api_key, model=model or None)
    except UnknownProvider:
        return None


def resolve_agent_providers(
    db: Session,
    *,
    agent: str,
    capability: ProviderCapability | str,
    settings: Settings | None = None,
) -> AgentProviders:
    """Build the configured primary/fallback providers for an agent."""
    capability = ProviderCapability(capability)
    config = db.scalar(
        select(AgentProviderConfig).where(
            AgentProviderConfig.agent == agent,
            AgentProviderConfig.capability == capability,
        )
    )
    if config is None:
        return AgentProviders()
    return AgentProviders(
        primary=_build(
            db, config.primary_provider, capability, agent, settings, config.model
        ),
        fallback=_build(
            db, config.fallback_provider, capability, agent, settings, config.model
        ),
    )
