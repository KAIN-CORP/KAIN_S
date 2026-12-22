"""Alert recording (deduplicated) and delivery (Telegram/email/log)."""

from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage
from typing import Any
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from shared.config import Settings
from shared.db.base import utcnow
from shared.db.models import AlertEvent, AlertSeverity

logger = logging.getLogger("orchestrator.alerts")


def record_alert(
    db: Session,
    *,
    code: str,
    severity: AlertSeverity,
    message: str,
    dedupe_key: str,
    details: dict[str, Any] | None = None,
) -> AlertEvent | None:
    """Stage a new alert unless the dedupe key was already seen.

    The caller owns the transaction. Returns None for duplicates.
    """
    existing = db.scalar(select(AlertEvent).where(AlertEvent.dedupe_key == dedupe_key))
    if existing is not None:
        return None
    event = AlertEvent(
        code=code,
        severity=severity,
        message=message,
        dedupe_key=dedupe_key,
        details=details or {},
    )
    db.add(event)
    db.flush()
    return event


def _send_telegram(settings: Settings, text: str) -> bool:
    if not (settings.telegram_bot_token and settings.telegram_chat_id):
        return False
    try:
        response = httpx.post(
            f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage",
            json={"chat_id": settings.telegram_chat_id, "text": text},
            timeout=10,
        )
        return response.is_success
    except httpx.HTTPError as exc:
        # Never include the request URL: it contains the bot token.
        logger.warning("alert.telegram_failed", extra={"error": type(exc).__name__})
        return False


def _send_email(settings: Settings, subject: str, body: str) -> bool:
    if not (settings.smtp_url and settings.alert_email):
        return False
    parsed = urlparse(settings.smtp_url)
    if not parsed.hostname:
        return False
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.alert_email
    message["To"] = settings.alert_email
    message.set_content(body)
    try:
        with smtplib.SMTP(parsed.hostname, parsed.port or 587, timeout=10) as smtp:
            smtp.starttls()
            if parsed.username:
                smtp.login(parsed.username, parsed.password or "")
            smtp.send_message(message)
        return True
    except (OSError, smtplib.SMTPException) as exc:
        logger.warning("alert.email_failed", extra={"error": type(exc).__name__})
        return False


def deliver_alert(settings: Settings, event: AlertEvent) -> str | None:
    """Deliver to the first configured channel. Returns the channel used."""
    text = f"[{event.severity.value.upper()}] {event.code}: {event.message}"
    if _send_telegram(settings, text):
        return "telegram"
    if _send_email(settings, f"AutoReel alert: {event.code}", text):
        return "email"
    logger.warning(
        "alert.logged_only",
        extra={
            "code": event.code,
            "severity": event.severity.value,
            "alert_message": event.message,
        },
    )
    return None


def notify(
    db: Session,
    settings: Settings,
    *,
    code: str,
    severity: AlertSeverity,
    message: str,
    dedupe_key: str,
    details: dict[str, Any] | None = None,
) -> AlertEvent | None:
    """Record + deliver one alert. The caller commits the session."""
    event = record_alert(
        db,
        code=code,
        severity=severity,
        message=message,
        dedupe_key=dedupe_key,
        details=details,
    )
    if event is None:
        return None
    channel = deliver_alert(settings, event)
    if channel:
        event.delivered_at = utcnow()
        event.details = {**event.details, "delivery": channel}
    return event
