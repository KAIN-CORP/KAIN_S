"""Alerts for the Publisher.

Every alert is always written as one structured JSON log line. Telegram is
optional and only used when both a bot token and a chat id are configured.

Never put cookies, tokens or profile contents in an alert: they end up in logs
and in the Telegram chat.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Alert:
    """A human-actionable Publisher event."""

    kind: str
    message: str
    job_id: str | None = None
    platform: str | None = None
    screenshot: str | None = None

    def as_fields(self) -> dict[str, str]:
        # "message" is reserved on LogRecord, so the alert text is logged as
        # "detail" (the logger's own message stays "publisher_alert").
        fields = {"kind": self.kind, "detail": self.message}
        if self.job_id:
            fields["job_id"] = self.job_id
        if self.platform:
            fields["platform"] = self.platform
        if self.screenshot:
            fields["screenshot"] = self.screenshot
        return fields


class Alerter:
    """Structured log always; Telegram when configured.

    ``client`` is injectable so tests can use ``httpx.MockTransport`` and never
    touch the network.
    """

    def __init__(
        self,
        *,
        telegram_bot_token: str | None = None,
        telegram_chat_id: str | None = None,
        client: httpx.Client | None = None,
        timeout: float = 5.0,
    ) -> None:
        self._token = telegram_bot_token
        self._chat_id = telegram_chat_id
        self._client = client
        self._timeout = timeout

    @property
    def telegram_enabled(self) -> bool:
        return bool(self._token and self._chat_id)

    def send(self, alert: Alert) -> bool:
        """Log the alert and try Telegram. Returns True when Telegram accepted it."""
        logger.error("publisher_alert", extra=alert.as_fields())
        if not self.telegram_enabled:
            return False

        text = f"[AutoReel Publisher] {alert.kind}: {alert.message}"
        if alert.job_id:
            text += f"\njob: {alert.job_id}"
        if alert.platform:
            text += f"\nplatform: {alert.platform}"
        if alert.screenshot:
            text += f"\nscreenshot: {alert.screenshot}"

        owns_client = self._client is None
        client = self._client or httpx.Client(timeout=self._timeout)
        try:
            response = client.post(
                f"https://api.telegram.org/bot{self._token}/sendMessage",
                json={"chat_id": self._chat_id, "text": text},
            )
            response.raise_for_status()
            return True
        except Exception as exc:  # alerts must never crash a publish run
            logger.warning(
                "publisher_alert_delivery_failed",
                extra={"kind": alert.kind, "error": type(exc).__name__},
            )
            return False
        finally:
            if owns_client:
                client.close()
