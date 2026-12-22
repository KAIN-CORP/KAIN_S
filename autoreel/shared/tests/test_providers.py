"""Provider registry and HTTP adapter tests (no network: MockTransport)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest

from shared.providers import (
    ProviderAuthError,
    ProviderCapability,
    ProviderRateLimitError,
    ProviderUnavailableError,
    UnknownProvider,
    build_provider,
    call_with_fallback,
    provider_catalog,
)
from shared.providers.adapters import (
    AnthropicLLM,
    ElevenLabsTTS,
    GeminiLLM,
    OpenAILLM,
    PexelsImage,
)
from shared.providers.mock import MockImage, MockLLM, MockResearch, MockTTS


def run(coro):
    return asyncio.run(coro)


def client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_catalog_lists_mocks_and_real_adapters() -> None:
    catalog = provider_catalog()
    assert "mock" in catalog["llm"]
    assert "openai" in catalog["llm"]
    assert "anthropic" in catalog["llm"]
    assert "gemini" in catalog["llm"]
    assert "elevenlabs" in catalog["tts"]
    assert "pexels" in catalog["image"]


def test_unknown_provider_is_explicit() -> None:
    with pytest.raises(UnknownProvider, match="runway"):
        build_provider("runway", ProviderCapability.VIDEO)


def test_mock_llm_returns_scripted_responses() -> None:
    provider = MockLLM(responses=["first", "second"])
    assert run(provider.generate("prompt one")).text == "first"
    assert run(provider.generate("prompt two")).text == "second"
    assert provider.calls == ["prompt one", "prompt two"]


def test_mock_media_providers_write_files(tmp_path: Path) -> None:
    audio = run(MockTTS().synthesize("hello world", voice="narrator", out_path=str(tmp_path / "a.mp3")))
    image = run(MockImage().generate_image("a castle", out_path=str(tmp_path / "i.png")))
    assert Path(audio.path).exists()
    assert Path(image.path).exists()
    assert image.license == "generated (mock)"


def test_mock_research() -> None:
    results = run(MockResearch().search("lost colony", limit=2))
    assert len(results) == 2
    assert results[0].url.startswith("https://example.org")


def test_fallback_runs_on_provider_error() -> None:
    primary = MockLLM()
    fallback = MockLLM()
    calls = []

    async def operation(provider):
        calls.append(provider)
        if provider is primary:
            raise ProviderUnavailableError("primary down")
        return "ok"

    assert run(call_with_fallback(primary, fallback, operation)) == "ok"
    assert calls == [primary, fallback]


def test_fallback_does_not_mask_programming_errors() -> None:
    primary = MockLLM()
    fallback = MockLLM()
    calls = []

    async def operation(provider):
        calls.append(provider)
        raise ValueError("bug")

    with pytest.raises(ValueError):
        run(call_with_fallback(primary, fallback, operation))
    assert calls == [primary]


def test_no_fallback_reraises() -> None:
    primary = MockLLM()

    async def operation(provider):
        raise ProviderUnavailableError("down")

    with pytest.raises(ProviderUnavailableError):
        run(call_with_fallback(primary, None, operation))


def test_openai_generate_parses_response() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer sk-test"
        return httpx.Response(
            200,
            json={
                "model": "gpt-4o-mini",
                "choices": [{"message": {"content": "hello"}}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 2},
            },
        )

    provider = OpenAILLM("sk-test", client=client(handler))
    result = run(provider.generate("hi", system="be brief"))
    assert result.text == "hello"
    assert result.usage.input_tokens == 3
    assert result.usage.output_tokens == 2


def test_openai_validate_key() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        return httpx.Response(200, json={"data": []})

    assert run(OpenAILLM("sk-test", client=client(handler)).validate_key()) is True
    assert seen["path"] == "/v1/models"
    assert run(OpenAILLM("", client=client(handler)).validate_key()) is False


def test_openai_error_mapping() -> None:
    provider_401 = OpenAILLM("bad", client=client(lambda request: httpx.Response(401)))
    with pytest.raises(ProviderAuthError):
        run(provider_401.generate("hi"))

    provider_429 = OpenAILLM("slow", client=client(lambda request: httpx.Response(429)))
    with pytest.raises(ProviderRateLimitError):
        run(provider_429.generate("hi"))

    provider_500 = OpenAILLM("down", client=client(lambda request: httpx.Response(500)))
    with pytest.raises(ProviderUnavailableError):
        run(provider_500.generate("hi"))


def test_anthropic_generate_parses_blocks() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-api-key"] == "ak-test"
        assert request.headers["anthropic-version"]
        return httpx.Response(
            200,
            json={
                "model": "claude-test",
                "content": [{"type": "text", "text": "part one "}, {"type": "text", "text": "part two"}],
                "usage": {"input_tokens": 5, "output_tokens": 4},
            },
        )

    result = run(AnthropicLLM("ak-test", client=client(handler)).generate("hi"))
    assert result.text == "part one part two"
    assert result.usage.output_tokens == 4


def test_gemini_generate_parses_candidates() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["key"] == "g-test"
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": "gemini says hi"}]}}],
                "usageMetadata": {"promptTokenCount": 7, "candidatesTokenCount": 3},
            },
        )

    result = run(GeminiLLM("g-test", client=client(handler)).generate("hi"))
    assert result.text == "gemini says hi"
    assert result.usage.input_tokens == 7


def test_elevenlabs_writes_audio(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/text-to-speech/voice-1"
        return httpx.Response(200, content=b"fake-mp3-bytes")

    out = tmp_path / "voice.mp3"
    result = run(ElevenLabsTTS("el-test", client=client(handler)).synthesize("hello there", voice="voice-1", out_path=str(out)))
    assert out.read_bytes() == b"fake-mp3-bytes"
    assert result.voice == "voice-1"


def test_pexels_searches_then_downloads(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/search":
            assert request.headers["authorization"] == "pexels-key"
            return httpx.Response(
                200,
                json={
                    "photos": [
                        {
                            "url": "https://www.pexels.com/photo/1",
                            "src": {"large2x": "https://images.example/photo.jpg", "original": "https://images.example/original.jpg"},
                        }
                    ]
                },
            )
        return httpx.Response(200, content=b"jpeg-bytes")

    out = tmp_path / "stock.jpg"
    result = run(PexelsImage("pexels-key", client=client(handler)).generate_image("castle", out_path=str(out)))
    assert out.read_bytes() == b"jpeg-bytes"
    assert result.license == "Pexels License"
    assert result.source_url == "https://www.pexels.com/photo/1"
