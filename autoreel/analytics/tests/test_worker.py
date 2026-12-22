"""Worker wiring: explicit task names and the dedicated queue."""

from __future__ import annotations


def test_task_names_and_queue() -> None:
    from app.tasks import collect_tick, weekly_report
    from app.worker import celery

    assert collect_tick.name == "analytics.tasks.collect_tick"
    assert weekly_report.name == "analytics.tasks.weekly_report"
    assert celery.conf.task_default_queue == "analytics"


def test_beat_schedule_uses_prefixed_names() -> None:
    from app.worker import celery

    schedule = celery.conf.beat_schedule
    assert schedule["analytics-collect-tick"]["task"] == "analytics.tasks.collect_tick"
    assert schedule["analytics-weekly-report"]["task"] == "analytics.tasks.weekly_report"
