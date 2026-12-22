"""Celery tasks for the Gatherer.

Task names are explicit and globally unique (never the default
``app.tasks.*``): ``gatherer.tasks.research_channel`` and
``gatherer.tasks.research_tick``.
"""

from __future__ import annotations

import asyncio
import logging
from uuid import UUID

from sqlalchemy import select

from app.db import get_session_factory
from app.research import ChannelNotFoundError, run_research
from app.worker import celery
from shared.db.models import Channel
from shared.db.session import session_scope

logger = logging.getLogger(__name__)


def _run_channel(channel_id: UUID) -> dict:
    with session_scope(get_session_factory()) as db:
        result = asyncio.run(run_research(channel_id, db))
    return result.as_dict()


@celery.task(
    name="gatherer.tasks.research_channel",
    bind=True,
    max_retries=2,
    default_retry_delay=60,
)
def research_channel(self, channel_id: str) -> dict:
    """Research one channel and persist its brief."""
    logger.info("research.task_started", extra={"channel_id": channel_id})
    try:
        return _run_channel(UUID(channel_id))
    except ChannelNotFoundError:
        logger.warning("research.channel_not_found", extra={"channel_id": channel_id})
        return {"status": "skipped", "reason": "channel_not_found", "channel_id": channel_id}
    except Exception as exc:
        logger.exception("research.task_failed", extra={"channel_id": channel_id})
        raise self.retry(exc=exc) from exc


@celery.task(name="gatherer.tasks.research_tick")
def research_tick() -> dict:
    """Periodic fan-out: queue research for every active channel."""
    with session_scope(get_session_factory()) as db:
        channel_ids = [
            str(channel_id)
            for channel_id in db.scalars(
                select(Channel.id).where(Channel.is_active.is_(True))
            )
        ]
    for channel_id in channel_ids:
        research_channel.delay(channel_id)
    logger.info("research.tick", extra={"channels": len(channel_ids)})
    return {"status": "ok", "queued": channel_ids}
