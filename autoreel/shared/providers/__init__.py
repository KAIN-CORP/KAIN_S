"""Provider abstraction: agent code depends on interfaces, never SDKs.

Concrete adapters (OpenAI, Anthropic, Gemini, ElevenLabs, Pexels, Pixabay) and
mock providers live in :mod:`shared.providers.adapters` /
:mod:`shared.providers.mock`. Each agent gets a primary and a fallback provider
per capability, configured from the dashboard.
"""

from shared.providers.base import (
    AssetResult,
    AudioResult,
    CostEstimate,
    ImageProvider,
    LLMProvider,
    LLMResult,
    Provider,
    ProviderAuthError,
    ProviderCapability,
    ProviderError,
    ProviderRateLimitError,
    ProviderUnavailableError,
    ResearchProvider,
    SearchResult,
    TTSProvider,
    Usage,
    VideoGenProvider,
    VisionProvider,
)
from shared.providers.fallback import call_with_fallback
from shared.providers.registry import (
    UnknownProvider,
    build_provider,
    provider_catalog,
    register_provider,
)

__all__ = [
    "AssetResult",
    "AudioResult",
    "CostEstimate",
    "ImageProvider",
    "LLMProvider",
    "LLMResult",
    "Provider",
    "ProviderAuthError",
    "ProviderCapability",
    "ProviderError",
    "ProviderRateLimitError",
    "ProviderUnavailableError",
    "ResearchProvider",
    "SearchResult",
    "TTSProvider",
    "UnknownProvider",
    "Usage",
    "VideoGenProvider",
    "VisionProvider",
    "build_provider",
    "call_with_fallback",
    "provider_catalog",
    "register_provider",
]
