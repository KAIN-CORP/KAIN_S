"""Interfaces every AI/media provider adapter must implement."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar


class ProviderCapability(StrEnum):
    """What a provider can do. Agents are configured per capability."""

    LLM = "llm"
    RESEARCH = "research"
    TTS = "tts"
    VIDEO = "video"
    IMAGE = "image"
    VISION = "vision"


class ProviderError(Exception):
    """Base provider failure."""


class ProviderAuthError(ProviderError):
    """Invalid or expired API key."""


class ProviderRateLimitError(ProviderError):
    """Provider asked us to back off."""


class ProviderUnavailableError(ProviderError):
    """Timeout, 5xx or network failure -- the orchestrator may try the fallback."""


@dataclass(frozen=True, slots=True)
class CostEstimate:
    """Estimated spend for one call, logged to ``cost_logs`` after execution."""

    amount: Decimal
    currency: str = "USD"
    unit: str = "request"


@dataclass(frozen=True, slots=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass(frozen=True, slots=True)
class LLMResult:
    text: str
    usage: Usage = field(default_factory=Usage)
    model: str = ""


@dataclass(frozen=True, slots=True)
class SearchResult:
    title: str
    url: str
    snippet: str
    published_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class AssetResult:
    """A generated or stock media file with its license provenance."""

    path: str
    mime_type: str
    license: str
    source_url: str | None = None
    cost: Decimal = Decimal("0")


@dataclass(frozen=True, slots=True)
class AudioResult:
    path: str
    duration_seconds: float
    voice: str


class Provider(ABC):
    """Common lifecycle for every provider adapter."""

    name: ClassVar[str] = "provider"

    def __init__(self, api_key: str | None = None, **options: Any) -> None:
        self._api_key = api_key
        self.options = options

    @property
    def api_key(self) -> str | None:
        """The credential. Never log or serialize this value."""
        return self._api_key

    @abstractmethod
    async def validate_key(self) -> bool:
        """Cheap live check used by the dashboard's "Test" button."""

    @abstractmethod
    async def estimate_cost(self, request: Any) -> CostEstimate:
        """Estimate spend before running so budgets can refuse the call."""


class LLMProvider(Provider):
    @abstractmethod
    async def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        max_tokens: int = 1024,
        temperature: float = 0.7,
    ) -> LLMResult:
        """Generate text."""


class ResearchProvider(Provider):
    @abstractmethod
    async def search(self, query: str, *, limit: int = 10) -> list[SearchResult]:
        """Search the web/news and return sources."""


class TTSProvider(Provider):
    @abstractmethod
    async def synthesize(self, text: str, *, voice: str, out_path: str) -> AudioResult:
        """Render speech to an audio file."""


class VideoGenProvider(Provider):
    @abstractmethod
    async def generate_video(
        self,
        prompt: str,
        *,
        duration_seconds: float,
        aspect_ratio: str = "9:16",
        out_path: str,
    ) -> AssetResult:
        """Generate a video clip."""


class ImageProvider(Provider):
    @abstractmethod
    async def generate_image(
        self, prompt: str, *, size: str = "1024x1024", out_path: str
    ) -> AssetResult:
        """Generate a still image."""


class VisionProvider(Provider):
    @abstractmethod
    async def analyze(self, image_path: str, prompt: str) -> str:
        """Answer a question about an image (Publisher loop, Tester checks)."""
