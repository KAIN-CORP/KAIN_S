"""Celery application for the Analytics agent (queue ``analytics``)."""

from __future__ import annotations

from celery.schedules import crontab

from shared.runtime import create_celery_app

celery = create_celery_app("analytics", queue="analytics")

celery.conf.beat_schedule = {
    # Hourly tick: collect due 1h/24h/7d snapshots and refresh insights.
    "analytics-collect-tick": {
        "task": "analytics.tasks.collect_tick",
        "schedule": 60 * 60,
    },
    # Monday 09:00 UTC: weekly report + optional delivery.
    "analytics-weekly-report": {
        "task": "analytics.tasks.weekly_report",
        "schedule": crontab(day_of_week=1, hour=9, minute=0),
    },
}
