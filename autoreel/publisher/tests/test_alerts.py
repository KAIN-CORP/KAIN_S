"""Alerts: structured log always, Telegram only when configured."""

from __future__ import annotations

import json
import logging

import httpx

from app.alerts import Alert, Alerter


def test_alert_without_telegram_only_logs(caplog) -> None:
    alerter = Alerter()
    with caplog.at_level(logging.ERROR):
        sent = alerter.send(Alert(kind="captcha", message="CAPTCHA on YouTube"))

    assert sent is False
    record = next(r for r in caplog.records if r.message == "publisher_alert")
    assert record.kind == "captcha"  # type: ignore[attr-defined]
    assert record.detail == "CAPTCHA on YouTube"  # type: ignore[attr-defined]


def test_alert_sends_telegram_when_configured() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"ok": True})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    alerter = Alerter(
        telegram_bot_token="bot-secret", telegram_chat_id="42", client=client
    )

    sent = alerter.send(
        Alert(
            kind="human_intervention_required",
            message="2FA required",
            job_id="job-1",
            platform="youtube",
            screenshot="shots/1.png",
        )
    )

    assert sent is True
    assert len(requests) == 1
    request = requests[0]
    assert request.method == "POST"
    assert request.url.path.endswith("/sendMessage")
    payload = json.loads(request.content)
    assert payload["chat_id"] == "42"
    assert "2FA required" in payload["text"]
    assert "job-1" in payload["text"]


def test_telegram_failure_never_raises(caplog) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"ok": False})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    alerter = Alerter(
        telegram_bot_token="bot-secret", telegram_chat_id="42", client=client
    )

    with caplog.at_level(logging.WARNING):
        sent = alerter.send(Alert(kind="publish_failed", message="boom"))

    assert sent is False
    assert any(r.message == "publisher_alert_delivery_failed" for r in caplog.records)


def test_token_is_never_logged(caplog) -> None:
    client = httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200))
    )
    alerter = Alerter(
        telegram_bot_token="super-secret-token", telegram_chat_id="42", client=client
    )
    with caplog.at_level(logging.ERROR):
        alerter.send(Alert(kind="captcha", message="blocked"))
    assert "super-secret-token" not in caplog.text
