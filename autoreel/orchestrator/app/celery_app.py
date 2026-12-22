"""Celery application: JSON, UTC, heartbeat beat schedule.

P6 adds per-agent queues, exponential backoff, budgets and a dead-letter queue.
"""

from __future__ import annotations

from celery import Celery
from celery.schedules import crontab

from shared.config import get_settings
from shared.logging import configure_logging

settings = get_settings()
configure_logging("orchestrator-worker", settings.log_level)

celery = Celery("autoreel", broker=settings.redis_url, backend=settings.redis_url)

celery.conf.update(
    task_default_queue="orchestrator",
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    broker_connection_retry_on_startup=True,
    task_time_limit=60 * 30,
    task_soft_time_limit=60 * 25,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    beat_schedule={
        "orchestrator-heartbeat": {
            "task": "orchestrator.tasks.heartbeat",
            "schedule": 60.0,
        },
        "advance-pipeline": {
            "task": "orchestrator.tasks.advance_pipeline",
            "schedule": 60.0,
        },
        "sweep-stuck-jobs": {
            "task": "orchestrator.tasks.sweep_stuck_jobs",
            "schedule": 300.0,
        },
        "check-budgets": {
            "task": "orchestrator.tasks.check_budgets",
            "schedule": 900.0,
        },
        "dispatch-gatherer": {
            "task": "orchestrator.tasks.dispatch_gatherer",
            "schedule": crontab(minute=0, hour="*/6"),
        },
        "dispatch-publisher": {
            "task": "orchestrator.tasks.dispatch_publisher",
            "schedule": 300.0,
        },
        "dispatch-analytics": {
            "task": "orchestrator.tasks.dispatch_analytics",
            "schedule": crontab(minute=15),
        },
        "dispatch-weekly-report": {
            "task": "orchestrator.tasks.dispatch_weekly_report",
            "schedule": crontab(minute=0, hour=9, day_of_week="mon"),
        },
    },
)

celery.autodiscover_tasks(["app"])
