"""Publisher safety rails: daily cap and minimum gap between posts.

Counts come from ``publish_logs`` (successful publishes only), scoped to the
platform and channel that the manifest targets. The channel's ``daily_quota``
can only tighten the configured cap, never raise it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from shared.db.models import Job, PublishLog, PublishStatus
from shared.schemas.common import Platform


class SafetyError(Exception):
    """A publish must not start right now."""


class DailyCapReached(SafetyError):
    """The account already published its maximum number of posts today."""


class MinimumGapNotElapsed(SafetyError):
    """The last post is too recent; posting again would look robotic."""


def ensure_utc(value: datetime) -> datetime:
    """SQLite returns naive datetimes; normalize them to UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def day_start(now: datetime) -> datetime:
    utc = ensure_utc(now)
    return utc.replace(hour=0, minute=0, second=0, microsecond=0)


def count_published_today(
    db: Session, *, platform: Platform, channel_id: UUID | None, now: datetime
) -> int:
    stmt = (
        select(func.count())
        .select_from(PublishLog)
        .join(Job, Job.id == PublishLog.job_id)
        .where(
            PublishLog.platform == platform,
            PublishLog.status == PublishStatus.PUBLISHED,
            PublishLog.published_at >= day_start(now),
        )
    )
    if channel_id is not None:
        stmt = stmt.where(Job.channel_id == channel_id)
    return int(db.scalar(stmt) or 0)


def last_published_at(
    db: Session, *, platform: Platform, channel_id: UUID | None
) -> datetime | None:
    stmt = (
        select(func.max(PublishLog.published_at))
        .select_from(PublishLog)
        .join(Job, Job.id == PublishLog.job_id)
        .where(
            PublishLog.platform == platform,
            PublishLog.status == PublishStatus.PUBLISHED,
        )
    )
    if channel_id is not None:
        stmt = stmt.where(Job.channel_id == channel_id)
    value = db.scalar(stmt)
    return ensure_utc(value) if value is not None else None


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    """Outcome of a rate-limit check (useful for logs and tests)."""

    allowed: bool
    published_today: int
    daily_cap: int
    seconds_since_last: float | None
    min_gap_seconds: float
    reason: str = ""


def check_rate_limits(
    db: Session,
    *,
    platform: Platform,
    channel_id: UUID | None,
    daily_cap: int,
    min_gap_minutes: float,
    now: datetime | None = None,
) -> RateLimitDecision:
    """Return the decision, or raise :class:`SafetyError` when blocked."""
    now = ensure_utc(now or datetime.now(timezone.utc))
    published_today = count_published_today(
        db, platform=platform, channel_id=channel_id, now=now
    )
    last = last_published_at(db, platform=platform, channel_id=channel_id)
    since_last = (now - last).total_seconds() if last is not None else None
    min_gap_seconds = max(0.0, min_gap_minutes * 60)

    decision = RateLimitDecision(
        allowed=True,
        published_today=published_today,
        daily_cap=daily_cap,
        seconds_since_last=since_last,
        min_gap_seconds=min_gap_seconds,
    )
    if published_today >= daily_cap:
        raise DailyCapReached(
            f"Daily cap reached for {platform.value}: {published_today}/{daily_cap} posts today"
        )
    if since_last is not None and since_last < min_gap_seconds:
        raise MinimumGapNotElapsed(
            f"Minimum gap not elapsed for {platform.value}: "
            f"{int(since_last)}s since last post, need {int(min_gap_seconds)}s"
        )
    return decision
