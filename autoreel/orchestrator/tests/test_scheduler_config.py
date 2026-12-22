"""Beat schedule must cover every periodic job exactly once."""

from __future__ import annotations

from app.celery_app import celery


def test_beat_schedule_covers_periodic_jobs() -> None:
    schedule = celery.conf.beat_schedule
    expected = {
        "orchestrator-heartbeat",
        "advance-pipeline",
        "sweep-stuck-jobs",
        "check-budgets",
        "dispatch-gatherer",
        "dispatch-publisher",
        "dispatch-analytics",
        "dispatch-weekly-report",
    }
    assert expected <= set(schedule)
    for entry in schedule.values():
        assert entry["task"].startswith("orchestrator.tasks.")


def test_worker_queue_and_task_names_are_namespaced() -> None:
    from app import tasks  # noqa: F401  (registers the tasks)

    assert celery.conf.task_default_queue == "orchestrator"
    names = [name for name in celery.tasks if name.startswith("orchestrator.tasks.")]
    assert "orchestrator.tasks.advance_pipeline" in names
    assert "orchestrator.tasks.dispatch_weekly_report" in names
