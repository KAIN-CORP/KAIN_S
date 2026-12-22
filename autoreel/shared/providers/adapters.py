"""Concrete HTTP provider adapters.

Only stable, documented HTTP APIs are implemented here. Video-generation
vendors (Runway/Luma/Kling) change frequently and are added in P3 once real
credentials and vendor specs are available -- the registry reports a clear
error instead of pretending to support them.

All adapters accept an optional ``httpx.AsyncClient`` so tests can inject a
``MockTransport`` without network access.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path
from typing import Any, AsyncIterator

import httpx

from shared.providers.base import (
    AssetResult,
    AudioResult,
    CostEstimate,
    ImageProvider,
    LLMProvider,
    LLMResult,
    Provider,
    ProviderAuthError,
    ProviderError,
    ProviderRateLimitError,
    ProviderUnavailableError,
    TTSProvider,
    Usage,
)


def raise_for_provider_status(response: httpx.Response) -> None:
    """Map HTTP failures onto the provider error hierarchy."""
    if response.is_success:
        return
    detail = response.text[:300]
    if response.status_code in (401, 403):
        raise ProviderAuthError(f"Authentication failed (HTTP {response.status_code})")
    if response.status_code == 429:
        raise ProviderRateLimitError("Provider rate limit reached")
    if response.status_code >= 500:
        raise ProviderUnavailableError(f"Provider unavailable (HTTP {response.status_code})")
    raise ProviderError(f"Provider error HTTP {response.status_code}: {detail}")


class HTTPProvider(Provider):
    """Provider with an injectable async HTTP client."""

    timeout: float = 30.0

    def __init__(
        self,
        api_key: str | None = None,
        *,
        client: httpx.AsyncClient | None = None,
        timeout: float | None = None,
        **options: Any,
    ) -> None:
        super().__init__(api_key, **options)
        self._client = client
        self._timeout = timeout or self.timeout

    @asynccontextmanager
    async def http(self) -> AsyncIterator[httpx.AsyncClient]:
        if self._client is not None:
            yield self._client
            return
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            yield client


class OpenAILLM(HTTPProvider, LLMProvider):
    """OpenAI chat completions."""

    name = "openai"
    API_URL = "https://api.openai.com/v1/chat/completions"
    MODELS_URL = "https://api.openai.com/v1/models"
    DEFAULT_MODEL = "gpt-4o-mini"
    # Approximate USD per 1M tokens -- for budget estimates, not billing.
    INPUT_PRICE = Decimal("0.15")
    OUTPUT_PRICE = Decimal("0.60")

    def __init__(self, api_key: str | None = None, *, model: str | None = None, **options: Any) -> None:
        super().__init__(api_key, **options)
        self.model = model or self.DEFAULT_MODEL

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}

    async def validate_key(self) -> bool:
        if not self.api_key:
            return False
        async with self.http() as client:
            response = await client.get(self.MODELS_URL, headers=self._headers())
        return response.status_code == 200

    async def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        max_tokens: int = 1024,
        temperature: float = 0.7,
    ) -> LLMResult:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        async with self.http() as client:
            response = await client.post(
                self.API_URL,
                headers=self._headers(),
                json={
                    "model": self.model,
                    "messages": messages,
                    "max_tokens": max_tokens,
                    "temperature": temperature,
                },
            )
        raise_for_provider_status(response)
        data = response.json()
        usage = data.get("usage", {})
        return LLMResult(
            text=data["choices"][0]["message"]["content"],
            usage=Usage(
                input_tokens=usage.get("prompt_tokens", 0),
                output_tokens=usage.get("completion_tokens", 0),
            ),
            model=data.get("model", self.model),
        )

    async def estimate_cost(self, request: Any) -> CostEstimate:
        tokens = max(1, len(str(request)) // 4)
        amount = (Decimal(tokens) * self.INPUT_PRICE + Decimal(tokens) * self.OUTPUT_PRICE) / Decimal(1_000_000)
        return CostEstimate(amount=amount, unit="request")


class AnthropicLLM(HTTPProvider, LLMProvider):
    """Anthropic Messages API."""

    name = "anthropic"
    API_URL = "https://api.anthropic.com/v1/messages"
    MODELS_URL = "https://api.anthropic.com/v1/models"
    ANTHROPIC_VERSION = "2023-06-01"
    DEFAULT_MODEL = "claude-3-5-sonnet-latest"
    INPUT_PRICE = Decimal("3.00")
    OUTPUT_PRICE = Decimal("15.00")

    def __init__(self, api_key: str | None = None, *, model: str | None = None, **options: Any) -> None:
        super().__init__(api_key, **options)
        self.model = model or self.DEFAULT_MODEL

    def _headers(self) -> dict[str, str]:
        return {
            "x-api-key": self.api_key or "",
            "anthropic-version": self.ANTHROPIC_VERSION,
            "Content-Type": "application/json",
        }

    async def validate_key(self) -> bool:
        if not self.api_key:
            return False
        async with self.http() as client:
            response = await client.get(self.MODELS_URL, headers=self._headers())
        return response.status_code == 200

    async def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        max_tokens: int = 1024,
        temperature: float = 0.7,
    ) -> LLMResult:
        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system:
            payload["system"] = system
        async with self.http() as client:
            response = await client.post(self.API_URL, headers=self._headers(), json=payload)
        raise_for_provider_status(response)
        data = response.json()
        text = "".join(block.get("text", "") for block in data.get("content", []))
        usage = data.get("usage", {})
        return LLMResult(
            text=text,
            usage=Usage(
                input_tokens=usage.get("input_tokens", 0),
                output_tokens=usage.get("output_tokens", 0),
            ),
            model=data.get("model", self.model),
        )

    async def estimate_cost(self, request: Any) -> CostEstimate:
        tokens = max(1, len(str(request)) // 4)
        amount = (Decimal(tokens) * self.INPUT_PRICE + Decimal(tokens) * self.OUTPUT_PRICE) / Decimal(1_000_000)
        return CostEstimate(amount=amount, unit="request")


class GeminiLLM(HTTPProvider, LLMProvider):
    """Google Gemini generateContent API."""

    name = "gemini"
    BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
    DEFAULT_MODEL = "gemini-1.5-flash"
    INPUT_PRICE = Decimal("0.075")
    OUTPUT_PRICE = Decimal("0.30")

    def __init__(self, api_key: str | None = None, *, model: str | None = None, **options: Any) -> None:
        super().__init__(api_key, **options)
        self.model = model or self.DEFAULT_MODEL

    async def validate_key(self) -> bool:
        if not self.api_key:
            return False
        async with self.http() as client:
            response = await client.get(
                f"{self.BASE_URL}/models", params={"key": self.api_key}
            )
        return response.status_code == 200

    async def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        max_tokens: int = 1024,
        temperature: float = 0.7,
    ) -> LLMResult:
        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"maxOutputTokens": max_tokens, "temperature": temperature},
        }
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}
        async with self.http() as client:
            response = await client.post(
                f"{self.BASE_URL}/models/{self.model}:generateContent",
                params={"key": self.api_key},
                json=payload,
            )
        raise_for_provider_status(response)
        data = response.json()
        candidate = data["candidates"][0]
        text = "".join(part.get("text", "") for part in candidate["content"].get("parts", []))
        usage = data.get("usageMetadata", {})
        return LLMResult(
            text=text,
            usage=Usage(
                input_tokens=usage.get("promptTokenCount", 0),
                output_tokens=usage.get("candidatesTokenCount", 0),
            ),
            model=self.model,
        )

    async def estimate_cost(self, request: Any) -> CostEstimate:
        tokens = max(1, len(str(request)) // 4)
        amount = (Decimal(tokens) * self.INPUT_PRICE + Decimal(tokens) * self.OUTPUT_PRICE) / Decimal(1_000_000)
        return CostEstimate(amount=amount, unit="request")


class ElevenLabsTTS(HTTPProvider, TTSProvider):
    """ElevenLabs text-to-speech."""

    name = "elevenlabs"
    BASE_URL = "https://api.elevenlabs.io/v1"
    DEFAULT_MODEL = "eleven_multilingual_v2"

    def __init__(self, api_key: str | None = None, *, model: str | None = None, **options: Any) -> None:
        super().__init__(api_key, **options)
        self.model = model or self.DEFAULT_MODEL

    def _headers(self) -> dict[str, str]:
        return {"xi-api-key": self.api_key or "", "Content-Type": "application/json"}

    async def validate_key(self) -> bool:
        if not self.api_key:
            return False
        async with self.http() as client:
            response = await client.get(f"{self.BASE_URL}/voices", headers=self._headers())
        return response.status_code == 200

    async def synthesize(self, text: str, *, voice: str, out_path: str) -> AudioResult:
        async with self.http() as client:
            response = await client.post(
                f"{self.BASE_URL}/text-to-speech/{voice}",
                headers=self._headers(),
                json={"text": text, "model_id": self.model},
            )
        raise_for_provider_status(response)
        path = Path(out_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(response.content)
        # Exact duration requires probing the audio; estimate until P3 adds ffprobe.
        duration = max(1.0, len(text.split()) / 2.5)
        return AudioResult(path=str(path), duration_seconds=duration, voice=voice)

    async def estimate_cost(self, request: Any) -> CostEstimate:
        characters = len(str(request))
        return CostEstimate(amount=Decimal(characters) * Decimal("0.00003"), unit="1k chars")


class PexelsImage(HTTPProvider, ImageProvider):
    """Pexels stock photography (licensed, not generated)."""

    name = "pexels"
    SEARCH_URL = "https://api.pexels.com/v1/search"

    async def validate_key(self) -> bool:
        if not self.api_key:
            return False
        async with self.http() as client:
            response = await client.get(
                self.SEARCH_URL,
                headers={"Authorization": self.api_key},
                params={"query": "nature", "per_page": 1},
            )
        return response.status_code == 200

    async def generate_image(
        self, prompt: str, *, size: str = "1024x1024", out_path: str
    ) -> AssetResult:
        async with self.http() as client:
            response = await client.get(
                self.SEARCH_URL,
                headers={"Authorization": self.api_key},
                params={"query": prompt, "per_page": 1, "orientation": "portrait"},
            )
            raise_for_provider_status(response)
            photos = response.json().get("photos", [])
            if not photos:
                raise ProviderError(f"No Pexels results for: {prompt}")
            photo = photos[0]
            image_url = photo["src"].get("large2x") or photo["src"]["original"]
            image = await client.get(image_url)
        raise_for_provider_status(image)
        path = Path(out_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(image.content)
        return AssetResult(
            path=str(path),
            mime_type="image/jpeg",
            license="Pexels License",
            source_url=photo.get("url"),
        )

    async def estimate_cost(self, request: Any) -> CostEstimate:
        return CostEstimate(amount=Decimal("0"))


class PixabayImage(HTTPProvider, ImageProvider):
    """Pixabay stock photography (licensed, not generated)."""

    name = "pixabay"
    SEARCH_URL = "https://pixabay.com/api/"

    async def validate_key(self) -> bool:
        if not self.api_key:
            return False
        async with self.http() as client:
            response = await client.get(
                self.SEARCH_URL, params={"key": self.api_key, "q": "nature", "per_page": 3}
            )
        return response.status_code == 200

    async def generate_image(
        self, prompt: str, *, size: str = "1024x1024", out_path: str
    ) -> AssetResult:
        async with self.http() as client:
            response = await client.get(
                self.SEARCH_URL,
                params={"key": self.api_key, "q": prompt, "image_type": "photo", "per_page": 3},
            )
            raise_for_provider_status(response)
            hits = response.json().get("hits", [])
            if not hits:
                raise ProviderError(f"No Pixabay results for: {prompt}")
            hit = hits[0]
            image = await client.get(hit["largeImageURL"])
        raise_for_provider_status(image)
        path = Path(out_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(image.content)
        return AssetResult(
            path=str(path),
            mime_type="image/jpeg",
            license="Pixabay Content License",
            source_url=hit.get("pageURL"),
        )

    async def estimate_cost(self, request: Any) -> CostEstimate:
        return CostEstimate(amount=Decimal("0"))
