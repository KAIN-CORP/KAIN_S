"""Celery task names and the periodic dispatch scan."""

from __future__ import annotations

from app.tasks import publish_job_task, publish_tick
from app.worker import celery


def test_task_names_are_service_namespaced() -> None:
    assert publish_job_task.name == "publisher.tasks.publish_job"
    assert publish_tick.name == "publisher.tasks.publish_tick"


def test_publisher_queue_is_default() -> None:
    assert celery.conf.task_default_queue == "publisher"


def test_beat_schedule_has_publisher_tick() -> None:
    schedule = celery.conf.beat_schedule
    assert "publisher-tick" in schedule
    assert schedule["publisher-tick"]["task"] == "publisher.tasks.publish_tick"
