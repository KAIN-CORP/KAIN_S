"""Provider resolution for the Creator agent.

Routing comes from ``agent_provider_configs`` (agent ``creator``, one row per
capability). API keys are read from the environment or from the encrypted
secrets vault; if a key is missing or the adapter is unknown, the deterministic
mock provider is used so local development never needs credentials. Keys are
never logged.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from shared.config import get_settings
from shared.crypto import decrypt_secret, key_from_b64
from shared.db.models import AgentProviderConfig, Secret
from shared.providers.base import (
    ImageProvider,
    LLMProvider,
    ProviderCapability,
    TTSProvider,
    VideoGenProvider,
)
from shared.providers.registry import UnknownProvider, build_provider

logger = logging.getLogger("creator.providers")


@dataclass(frozen=True, slots=True)
class ProviderSet:
    """The four provider capabilities the pipeline needs."""

    llm: LLMProvider
    tts: TTSProvider
    video: VideoGenProvider
    image: ImageProvider


def _config_for(db: Session, capability: ProviderCapability) -> AgentProviderConfig | None:
    return db.scalar(
        select(AgentProviderConfig).where(
            AgentProviderConfig.agent == "creator",
            AgentProviderConfig.capability == capability,
        )
    )


def _api_key(db: Session, provider: str) -> str | None:
    """Environment first, then the encrypted vault (master key required)."""
    for name in (f"CREATOR_{provider.upper()}_API_KEY", f"{provider.upper()}_API_KEY"):
        value = os.environ.get(name)
        if value:
            return value

    secret = db.scalar(
        select(Secret).where(Secret.provider == provider, Secret.owner_agent == "creator")
    )
    if secret is None:
        return None
    master_key = get_settings().master_key
    if not master_key:
        return None
    try:
        return decrypt_secret(secret.encrypted_value, secret.nonce, key_from_b64(master_key))
    except Exception:
        # Wrong key/tampered ciphertext: fall back to mock instead of crashing.
        logger.warning("provider_secret_undecryptable", extra={"provider": provider})
        return None


def resolve_provider(db: Session, capability: ProviderCapability) -> Any:
    """Build the configured adapter, falling back to ``mock``."""
    config = _config_for(db, capability)
    name = config.primary_provider if config else "mock"
    model = config.model if config else ""
    options: dict[str, Any] = dict(config.options or {}) if config else {}
    if model:
        options.setdefault("model", model)

    api_key = _api_key(db, name) if name != "mock" else None
    if name != "mock" and api_key is None:
        logger.info(
            "provider_missing_key_fallback_mock",
            extra={"provider": name, "capability": capability.value},
        )
        return build_provider("mock", capability)

    try:
        return build_provider(name, capability, api_key=api_key, **options)
    except UnknownProvider:
        logger.warning(
            "provider_unknown_fallback_mock",
            extra={"provider": name, "capability": capability.value},
        )
        return build_provider("mock", capability)


def build_provider_set(db: Session) -> ProviderSet:
    """Resolve all four capabilities for one pipeline run."""
    return ProviderSet(
        llm=cast(LLMProvider, resolve_provider(db, ProviderCapability.LLM)),
        tts=cast(TTSProvider, resolve_provider(db, ProviderCapability.TTS)),
        video=cast(VideoGenProvider, resolve_provider(db, ProviderCapability.VIDEO)),
        image=cast(ImageProvider, resolve_provider(db, ProviderCapability.IMAGE)),
    )
