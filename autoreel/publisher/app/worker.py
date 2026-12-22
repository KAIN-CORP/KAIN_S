"""Celery application for the Publisher worker.

Listens on the ``publisher`` queue. ``publish_tick`` runs periodically and
dispatches due manifests; ``publish_job`` performs one publish.
"""

from __future__ import annotations

from shared.runtime import create_celery_app

from app.config import get_publisher_settings

celery = create_celery_app("publisher", queue="publisher")

celery.conf.beat_schedule = {
    "publisher-tick": {
        "task": "publisher.tasks.publish_tick",
        "schedule": get_publisher_settings().tick_interval_seconds,
    },
}
