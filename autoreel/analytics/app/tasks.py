"""Celery tasks for Analytics.

Task names are explicit and globally unique (prefix ``analytics.tasks.``) so
the Orchestrator and other agents can address them; the worker listens on the
``analytics`` queue only.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from app.collector import collect_snapshots, parse_windows
from app.config import get_analytics_settings
from app.db import SessionLocal
from app.delivery import deliver_report
from app.insights import write_channel_insights
from app.report import render_markdown, write_weekly_report
from app.sources.registry import build_source
from app.worker import celery
from shared.config import get_settings
from shared.db.session import session_scope
from shared.storage import build_storage

logger = logging.getLogger(__name__)


@celery.task(name="analytics.tasks.collect_tick")
def collect_tick() -> dict[str, Any]:
    """Hourly tick: take due snapshots and refresh the insight files."""
    settings = get_analytics_settings()
    now = datetime.now(timezone.utc)
    storage = build_storage(get_settings())

    with session_scope(SessionLocal) as session:
        collected = collect_snapshots(
            session,
            lambda platform: build_source(platform, settings=settings),
            now=now,
            windows=parse_windows(settings.window_names),
        )
        insight_keys = write_channel_insights(
            session, storage, now=now, prefix=settings.insights_prefix
        )

    payload = {"collected": collected.as_dict(), "insight_files": insight_keys}
    logger.info("analytics_collect_tick", extra=payload)
    return payload


@celery.task(name="analytics.tasks.weekly_report")
def weekly_report() -> dict[str, Any]:
    """Build, persist and (optionally) deliver the weekly report."""
    settings = get_analytics_settings()
    now = datetime.now(timezone.utc)
    storage = build_storage(get_settings())

    with session_scope(SessionLocal) as session:
        files = write_weekly_report(
            session, storage, now=now, prefix=settings.reports_prefix
        )

    delivery = deliver_report(render_markdown(files.report), settings=settings)
    payload = {
        "json": files.json_key,
        "markdown": files.markdown_key,
        "delivery": delivery,
    }
    logger.info("analytics_weekly_report", extra=payload)
    return payload
