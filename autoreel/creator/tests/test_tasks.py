"""Celery integration contract: namespaced task names and the creator queue."""

from __future__ import annotations

EXPECTED_TASKS = {
    "creator.tasks.produce_job",
    "creator.tasks.produce_tick",
    "creator.tasks.remediate_job",
    "creator.tasks.script",
    "creator.tasks.voice",
    "creator.tasks.visuals",
    "creator.tasks.captions",
    "creator.tasks.assemble",
    "creator.tasks.metadata",
    "creator.tasks.handoff",
}


def test_all_celery_tasks_are_namespaced_and_on_the_creator_queue() -> None:
    from app.tasks import celery

    names = set(celery.tasks)
    assert EXPECTED_TASKS <= names
    assert not {name for name in names if name.startswith("app.tasks.")}
    assert celery.conf.task_default_queue == "creator"
