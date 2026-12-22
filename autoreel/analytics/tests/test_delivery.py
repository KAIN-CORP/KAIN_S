"""Delivery: log-only fallback and Telegram with an injected HTTP client."""

from __future__ import annotations

import pytest

from app.config import AnalyticsSettings
from app.delivery import deliver_report


class FakeResponse:
    def raise_for_status(self) -> None:
        return None


class FakeClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def post(self, url: str, json: dict) -> FakeResponse:
        self.calls.append((url, json))
        return FakeResponse()


def test_delivery_falls_back_to_log(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "ANALYTICS_TELEGRAM_BOT_TOKEN",
        "ANALYTICS_TELEGRAM_CHAT_ID",
        "ANALYTICS_SMTP_HOST",
        "ANALYTICS_REPORT_EMAIL_TO",
    ):
        monkeypatch.delenv(name, raising=False)
    settings = AnalyticsSettings(
        telegram_bot_token=None,
        telegram_chat_id=None,
        smtp_host=None,
        report_email_to=None,
    )
    assert deliver_report("# report", settings=settings) == "log"


def test_telegram_delivery_uses_injected_client() -> None:
    client = FakeClient()
    settings = AnalyticsSettings(
        telegram_bot_token="test-token", telegram_chat_id="test-chat"
    )

    channel = deliver_report("# report", settings=settings, client=client)

    assert channel == "telegram"
    assert len(client.calls) == 1
    url, payload = client.calls[0]
    assert url.endswith("/sendMessage")
    assert "test-token" in url
    assert payload["chat_id"] == "test-chat"
    assert payload["text"] == "# report"
