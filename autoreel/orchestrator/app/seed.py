"""Idempotent seed data: owner account, demo channel and one pipeline chain.

Run with ``python -m app.seed`` (the orchestrator container does this on boot).
Safe to run repeatedly: every entity is looked up before creation.
"""

from __future__ import annotations

import logging

from sqlalchemy import select

from app.db import SessionLocal
from app.services.audit import record_audit
from shared.auth import hash_password
from shared.config import get_settings
from shared.db.models import (
    BriefRecord,
    BriefStatus,
    Channel,
    Idea,
    IdeaStatus,
    Job,
    User,
    UserRole,
)
from shared.state_machine import JobState, make_idempotency_key

logger = logging.getLogger("orchestrator.seed")


def seed() -> None:
    """Create the demo owner, channel and a BRIEFED demo job if missing."""
    settings = get_settings()
    owner_email = settings.seed_owner_email.strip().lower()

    with SessionLocal() as db:
        owner = db.scalar(select(User).where(User.email == owner_email))
        if owner is None:
            owner = User(
                email=owner_email,
                password_hash=hash_password(settings.seed_owner_password),
                role=UserRole.OWNER,
            )
            db.add(owner)
            db.flush()
            logger.info("seed.owner_created", extra={"email": owner_email})

        channel = db.scalar(select(Channel).where(Channel.name == "Demo Mysteries"))
        if channel is None:
            channel = Channel(
                name="Demo Mysteries",
                niche="unsolved mysteries and true stories",
                audience="Curious viewers who enjoy calm, well-researched storytelling",
                tone="calm, curious, cinematic",
                language="en",
                banned_topics=["minors", "medical advice", "election claims"],
                brand_kit={
                    "primary_color": "#0f172a",
                    "accent_color": "#f59e0b",
                    "font": "Inter",
                },
                voice={"provider": "mock", "name": "narrator", "speed": 1.0},
                posting_schedule={"days": ["mon", "thu"], "time_utc": "18:00"},
                daily_quota=1,
                platform_targets=["youtube", "instagram"],
            )
            db.add(channel)
            db.flush()
            logger.info("seed.channel_created", extra={"channel": channel.name})

        job_key = make_idempotency_key("seed", "demo-job-1")
        job = db.scalar(select(Job).where(Job.idempotency_key == job_key))
        if job is None:
            idea = Idea(
                channel_id=channel.id,
                topic="The Lost Colony of Roanoke",
                score=82.5,
                sources=[
                    {
                        "title": "Roanoke Colony",
                        "url": "https://en.wikipedia.org/wiki/Roanoke_Colony",
                    }
                ],
                status=IdeaStatus.ACCEPTED,
            )
            db.add(idea)
            db.flush()

            brief = BriefRecord(
                idea_id=idea.id,
                channel_id=channel.id,
                payload={"topic": "The Lost Colony of Roanoke", "format": "short"},
                status=BriefStatus.READY,
            )
            db.add(brief)
            db.flush()

            job = Job(
                channel_id=channel.id,
                brief_id=brief.id,
                status=JobState.BRIEFED,
                idempotency_key=job_key,
                payload={"topic": "The Lost Colony of Roanoke"},
            )
            db.add(job)
            db.flush()
            record_audit(
                db,
                actor="seed",
                action="job.created",
                entity_type="job",
                entity_id=job.id,
                details={"status": JobState.BRIEFED.value, "source": "seed"},
            )
            logger.info("seed.job_created", extra={"job_id": str(job.id)})

        db.commit()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    seed()
