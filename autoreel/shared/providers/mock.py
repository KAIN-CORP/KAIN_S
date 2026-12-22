"""Deterministic zero-cost providers for local development and E2E tests.

They return placeholder assets, never touch the network and are selected with
``provider="mock"``. Real providers replace them per capability.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

from shared.providers.base import (
    AssetResult,
    AudioResult,
    CostEstimate,
    ImageProvider,
    LLMProvider,
    LLMResult,
    ResearchProvider,
    SearchResult,
    TTSProvider,
    Usage,
    VideoGenProvider,
    VisionProvider,
)


class MockLLM(LLMProvider):
    """Returns scripted responses (or a deterministic echo) and records prompts."""

    name = "mock"

    def __init__(self, api_key: str | None = None, *, responses: list[str] | None = None, **options: Any) -> None:
        super().__init__(api_key, **options)
        self._responses = list(responses or [])
        self.calls: list[str] = []

    async def validate_key(self) -> bool:
        return True

    async def estimate_cost(self, request: Any) -> CostEstimate:
        return CostEstimate(amount=Decimal("0"))

    async def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        max_tokens: int = 1024,
        temperature: float = 0.7,
    ) -> LLMResult:
        self.calls.append(prompt)
        text = self._responses.pop(0) if self._responses else f"[mock-llm] {prompt[:160]}"
        return LLMResult(
            text=text, usage=Usage(input_tokens=len(prompt) // 4, output_tokens=len(text) // 4), model="mock"
        )


class MockResearch(ResearchProvider):
    name = "mock"

    def __init__(self, api_key: str | None = None, *, results: list[SearchResult] | None = None, **options: Any) -> None:
        super().__init__(api_key, **options)
        self._results = list(results or [])

    async def validate_key(self) -> bool:
        return True

    async def estimate_cost(self, request: Any) -> CostEstimate:
        return CostEstimate(amount=Decimal("0"))

    async def search(self, query: str, *, limit: int = 10) -> list[SearchResult]:
        if self._results:
            return self._results[:limit]
        return [
            SearchResult(
                title=f"Mock source {index + 1} for {query}",
                url=f"https://example.org/mock/{index + 1}",
                snippet=f"Deterministic mock snippet about {query}.",
            )
            for index in range(min(limit, 2))
        ]


class MockTTS(TTSProvider):
    name = "mock"

    async def validate_key(self) -> bool:
        return True

    async def estimate_cost(self, request: Any) -> CostEstimate:
        return CostEstimate(amount=Decimal("0"))

    async def synthesize(self, text: str, *, voice: str, out_path: str) -> AudioResult:
        path = Path(out_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"[mock audio voice={voice}] {text}", encoding="utf-8")
        return AudioResult(path=str(path), duration_seconds=max(1.0, len(text.split()) / 2.5), voice=voice)


class MockVideo(VideoGenProvider):
    name = "mock"

    async def validate_key(self) -> bool:
        return True

    async def estimate_cost(self, request: Any) -> CostEstimate:
        return CostEstimate(amount=Decimal("0"))

    async def generate_video(
        self,
        prompt: str,
        *,
        duration_seconds: float,
        aspect_ratio: str = "9:16",
        out_path: str,
    ) -> AssetResult:
        path = Path(out_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            f"[mock video {aspect_ratio} {duration_seconds}s] {prompt}", encoding="utf-8"
        )
        return AssetResult(
            path=str(path), mime_type="video/mp4", license="generated (mock)", source_url=None
        )


class MockImage(ImageProvider):
    name = "mock"

    async def validate_key(self) -> bool:
        return True

    async def estimate_cost(self, request: Any) -> CostEstimate:
        return CostEstimate(amount=Decimal("0"))

    async def generate_image(
        self, prompt: str, *, size: str = "1024x1024", out_path: str
    ) -> AssetResult:
        path = Path(out_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"[mock image {size}] {prompt}", encoding="utf-8")
        return AssetResult(
            path=str(path), mime_type="image/png", license="generated (mock)", source_url=None
        )


class MockVision(VisionProvider):
    name = "mock"

    def __init__(self, api_key: str | None = None, *, answer: str | None = None, **options: Any) -> None:
        super().__init__(api_key, **options)
        self._answer = answer

    async def validate_key(self) -> bool:
        return True

    async def estimate_cost(self, request: Any) -> CostEstimate:
        return CostEstimate(amount=Decimal("0"))

    async def analyze(self, image_path: str, prompt: str) -> str:
        return self._answer or f"[mock-vision] {prompt} (image: {image_path})"
