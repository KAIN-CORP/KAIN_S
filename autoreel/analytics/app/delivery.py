"""Optional weekly-report delivery (Telegram or email), log-only fallback.

No network is touched unless a delivery channel is configured. Tests cover
the fallback and the Telegram path with an injected HTTP client.
"""

from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage

import httpx

from app.config import AnalyticsSettings

logger = logging.getLogger(__name__)

TELEGRAM_API = "https://api.telegram.org"


def deliver_report(
    markdown: str,
    *,
    settings: AnalyticsSettings,
    client: httpx.Client | None = None,
) -> str:
    """Deliver ``markdown`` and return the channel used (``telegram``/``email``/``log``)."""
    if settings.telegram_bot_token and settings.telegram_chat_id:
        _send_telegram(markdown, settings=settings, client=client)
        return "telegram"
    if settings.smtp_host and settings.report_email_to:
        _send_email(markdown, settings=settings)
        return "email"
    logger.info(
        "weekly_report_delivery_skipped",
        extra={"reason": "no Telegram or email delivery configured"},
    )
    return "log"


def _send_telegram(
    text: str,
    *,
    settings: AnalyticsSettings,
    client: httpx.Client | None = None,
) -> None:
    owns_client = client is None
    http = client or httpx.Client(timeout=10.0)
    try:
        response = http.post(
            f"{TELEGRAM_API}/bot{settings.telegram_bot_token}/sendMessage",
            json={
                "chat_id": settings.telegram_chat_id,
                "text": text[:4000],
                "disable_web_page_preview": True,
            },
        )
        response.raise_for_status()
    finally:
        if owns_client:
            http.close()


def _send_email(text: str, *, settings: AnalyticsSettings) -> None:
    message = EmailMessage()
    message["From"] = settings.report_email_from or settings.smtp_username or "autoreel@localhost"
    message["To"] = settings.report_email_to
    message["Subject"] = "AutoReel weekly report"
    message.set_content(text)
    with smtplib.SMTP(settings.smtp_host or "", settings.smtp_port, timeout=15) as smtp:
        smtp.starttls()
        if settings.smtp_username:
            smtp.login(settings.smtp_username, settings.smtp_password or "")
        smtp.send_message(message)
