"""Celery application for the Gatherer (queue: ``gatherer``)."""

from __future__ import annotations

from shared.runtime import create_celery_app

celery = create_celery_app("gatherer", queue="gatherer")

# Research every active channel on the 6-hour default cadence. The tick task
# fans out to one "gatherer.tasks.research_channel" task per channel.
celery.conf.beat_schedule = {
    "gatherer-research-tick": {
        "task": "gatherer.tasks.research_tick",
        "schedule": 6 * 60 * 60,
    }
}
