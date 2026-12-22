"""Orchestrator Celery tasks: scheduling, sweeps, budgets and fan-out dispatch.

Task names are globally unique (``orchestrator.tasks.*``) because every agent
shares one Redis broker.
"""

from __future__ import annotations

import logging

from app.celery_app import celery
from app.db import SessionLocal
from app.services import maintenance
from app.services.budgets import budget_status
from app.services.control import KillSwitchEngaged, ensure_running, get_kill_switch
from app.services.pipeline import PipelineAction, apply_actions, plan_actions
from shared.config import get_settings
from shared.db.base import utcnow

logger = logging.getLogger(__name__)
settings = get_settings()


@celery.task(name="orchestrator.tasks.heartbeat")
def heartbeat() -> dict[str, str]:
    """Prove the worker and beat are connected to Redis."""
    now = utcnow().isoformat()
    logger.info("worker_heartbeat", extra={"at": now})
    return {"status": "ok", "at": now}


def _dispatch(action: PipelineAction) -> None:
    """Send one agent task to its queue."""
    assert action.task_name is not None
    celery.send_task(action.task_name, args=[str(action.job_id)], queue=action.queue)


@celery.task(name="orchestrator.tasks.advance_pipeline")
def advance_pipeline() -> dict[str, int | str]:
    """Move jobs to the next agent when their current step is done."""
    with SessionLocal() as db:
        try:
            ensure_running(db)
        except KillSwitchEngaged as exc:
            logger.info("pipeline.skipped", extra={"reason": exc.reason})
            return {"skipped": "kill_switch"}
        actions = plan_actions(db)
        applied = apply_actions(db, actions, _dispatch)
        return {"planned": len(actions), "applied": applied}


@celery.task(name="orchestrator.tasks.dispatch_gatherer")
def dispatch_gatherer() -> dict[str, str]:
    """Kick the Gatherer's periodic research tick."""
    with SessionLocal() as db:
        if get_kill_switch(db)["engaged"]:
            return {"skipped": "kill_switch"}
    celery.send_task("gatherer.tasks.research_tick", queue="gatherer")
    return {"dispatched": "gatherer.tasks.research_tick"}


@celery.task(name="orchestrator.tasks.dispatch_publisher")
def dispatch_publisher() -> dict[str, str]:
    """Kick the Publisher's due-manifest tick."""
    with SessionLocal() as db:
        if get_kill_switch(db)["engaged"]:
            return {"skipped": "kill_switch"}
    celery.send_task("publisher.tasks.publish_tick", queue="publisher")
    return {"dispatched": "publisher.tasks.publish_tick"}


@celery.task(name="orchestrator.tasks.dispatch_analytics")
def dispatch_analytics() -> dict[str, str]:
    """Kick the Analytics snapshot/report tick."""
    with SessionLocal() as db:
        if get_kill_switch(db)["engaged"]:
            return {"skipped": "kill_switch"}
    celery.send_task("analytics.tasks.collect_tick", queue="analytics")
    return {"dispatched": "analytics.tasks.collect_tick"}


@celery.task(name="orchestrator.tasks.dispatch_weekly_report")
def dispatch_weekly_report() -> dict[str, str]:
    """Kick the Analytics weekly report (Monday morning)."""
    with SessionLocal() as db:
        if get_kill_switch(db)["engaged"]:
            return {"skipped": "kill_switch"}
    celery.send_task("analytics.tasks.weekly_report", queue="analytics")
    return {"dispatched": "analytics.tasks.weekly_report"}


@celery.task(name="orchestrator.tasks.check_budgets")
def check_budgets() -> dict[str, int]:
    """Alert when any active limit crosses its warning/exceeded threshold."""
    with SessionLocal() as db:
        raised = maintenance.check_budgets(db, settings)
        db.commit()
    return {"raised": raised}


@celery.task(name="orchestrator.tasks.sweep_stuck_jobs")
def sweep_stuck_jobs() -> dict[str, int]:
    """Flag jobs that stopped moving and add them to the human review queue."""
    with SessionLocal() as db:
        flagged = maintenance.sweep_stuck_jobs(db, settings)
        db.commit()
    return {"flagged": flagged}


@celery.task(name="orchestrator.tasks.pipeline_status")
def pipeline_status() -> dict[str, str]:
    """Cheap control-plane summary used by ops checks."""
    with SessionLocal() as db:
        kill = get_kill_switch(db)
        sample = budget_status(db)
    return {
        "kill_switch": "engaged" if kill["engaged"] else "released",
        "budget_level": sample.level,
    }
