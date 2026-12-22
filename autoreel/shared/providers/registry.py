"""Provider registry: name + capability -> adapter class."""

from __future__ import annotations

from typing import Any

from shared.providers.adapters import (
    AnthropicLLM,
    ElevenLabsTTS,
    GeminiLLM,
    OpenAILLM,
    PexelsImage,
    PixabayImage,
)
from shared.providers.base import Provider, ProviderCapability, ProviderError
from shared.providers.mock import (
    MockImage,
    MockLLM,
    MockResearch,
    MockTTS,
    MockVideo,
    MockVision,
)

_REGISTRY: dict[tuple[str, ProviderCapability], type[Provider]] = {
    ("openai", ProviderCapability.LLM): OpenAILLM,
    ("anthropic", ProviderCapability.LLM): AnthropicLLM,
    ("gemini", ProviderCapability.LLM): GeminiLLM,
    ("elevenlabs", ProviderCapability.TTS): ElevenLabsTTS,
    ("pexels", ProviderCapability.IMAGE): PexelsImage,
    ("pixabay", ProviderCapability.IMAGE): PixabayImage,
    ("mock", ProviderCapability.LLM): MockLLM,
    ("mock", ProviderCapability.RESEARCH): MockResearch,
    ("mock", ProviderCapability.TTS): MockTTS,
    ("mock", ProviderCapability.VIDEO): MockVideo,
    ("mock", ProviderCapability.IMAGE): MockImage,
    ("mock", ProviderCapability.VISION): MockVision,
}


class UnknownProvider(ProviderError):
    """No adapter registered for that name/capability pair."""


def register_provider(name: str, capability: ProviderCapability | str, cls: type[Provider]) -> None:
    """Register an adapter (used by tests and future plugin packages)."""
    _REGISTRY[(name, ProviderCapability(capability))] = cls


def build_provider(
    name: str,
    capability: ProviderCapability | str,
    *,
    api_key: str | None = None,
    **options: Any,
) -> Provider:
    """Instantiate an adapter or explain what is available."""
    capability = ProviderCapability(capability)
    try:
        cls = _REGISTRY[(name, capability)]
    except KeyError as exc:
        known = sorted(n for (n, c) in _REGISTRY if c == capability)
        raise UnknownProvider(
            f"No adapter registered for {name}/{capability.value}. "
            f"Available: {', '.join(known) or 'none'}."
        ) from exc
    return cls(api_key=api_key, **options)


def provider_catalog() -> dict[str, list[str]]:
    """All registered providers grouped by capability (for the dashboard)."""
    catalog: dict[str, list[str]] = {capability.value: [] for capability in ProviderCapability}
    for name, capability in sorted(_REGISTRY):
        catalog[capability.value].append(name)
    return catalog
