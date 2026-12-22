"""Per-channel insights: what topics, hooks, lengths and publish hours work.

The aggregation uses the latest snapshot per ``(video, platform)`` and the
video's ``metadata_`` (``topic_type``, ``hook_style``, ``length_bucket`` /
``duration_seconds``, ``publish_hour``) plus the publish time from
``publish_logs``.

Ranking score per video::

    engagement_rate = (likes + comments) / views
    score = views * (1 + engagement_rate) * (1 + ctr)

``ctr`` is a fraction (0.05 = 5%). Groups are ranked by the mean score, then
mean views, then value, so the order is fully deterministic.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.schemas import ChannelInsights, GroupMetrics
from app.timeutils import ensure_utc, utcnow
from shared.db.models import AnalyticsSnapshot, Channel, PublishLog, Video
from shared.handoff import write_json
from shared.schemas.common import Platform
from shared.storage import HandoffStorage

DIMENSIONS = ("topic_type", "hook_style", "length_bucket", "publish_hour")

#: ``(upper bound in seconds, label)``; anything longer is ``180s+``.
LENGTH_BUCKETS: tuple[tuple[float, str], ...] = (
    (30, "0-30s"),
    (60, "30-60s"),
    (180, "60-180s"),
)
LONG_LENGTH_LABEL = "180s+"


@dataclass(frozen=True, slots=True)
class Performance:
    """Latest known performance for one ``(video, platform)`` pair."""

    video_id: UUID
    channel_id: UUID
    platform: Platform
    published_at: datetime | None
    snapshot_at: datetime
    views: int
    watch_time_seconds: float
    likes: int
    comments: int
    ctr: float
    metadata: Mapping[str, Any]

    @property
    def engagement_rate(self) -> float:
        if self.views <= 0:
            return 0.0
        return round((self.likes + self.comments) / self.views, 6)

    @property
    def score(self) -> float:
        return round(
            self.views * (1 + self.engagement_rate) * (1 + max(self.ctr, 0.0)), 4
        )


def _length_bucket(metadata: Mapping[str, Any]) -> str | None:
    explicit = metadata.get("length_bucket")
    if explicit:
        return str(explicit)
    duration = metadata.get("duration_seconds", metadata.get("duration"))
    if duration is None:
        return None
    try:
        seconds = float(duration)
    except (TypeError, ValueError):
        return None
    for limit, label in LENGTH_BUCKETS:
        if seconds < limit:
            return label
    return LONG_LENGTH_LABEL


def _publish_hour_label(published_at: datetime | None) -> str | None:
    if published_at is None:
        return None
    return f"{ensure_utc(published_at).hour:02d}:00"


def _normalize_hour(value: Any) -> str:
    if isinstance(value, int):
        return f"{value:02d}:00"
    token = str(value)
    if token.isdigit():
        return f"{int(token):02d}:00"
    return token


def dimension_value(performance: Performance, dimension: str) -> str | None:
    """Extract one ranking dimension, or ``None`` when the data is missing."""
    metadata = performance.metadata
    if dimension == "topic_type":
        value = metadata.get("topic_type") or metadata.get("topic")
    elif dimension == "hook_style":
        value = metadata.get("hook_style")
    elif dimension == "length_bucket":
        return _length_bucket(metadata)
    elif dimension == "publish_hour":
        value = metadata.get("publish_hour")
        if value is None:
            return _publish_hour_label(performance.published_at)
        return _normalize_hour(value)
    else:  # pragma: no cover - guarded by DIMENSIONS
        raise ValueError(f"Unknown insight dimension: {dimension}")
    if value is None:
        return None
    token = str(value).strip()
    return token or None


def channel_performances(
    session: Session,
    channel_id: UUID | None = None,
    *,
    since: datetime | None = None,
) -> list[Performance]:
    """Latest snapshot per ``(video, platform)`` with its video metadata.

    ``since`` filters on ``snapshot_at`` (the window marker), so a weekly
    report naturally covers snapshots whose window falls inside the week.
    """
    stmt = select(AnalyticsSnapshot, Video).join(
        Video, Video.id == AnalyticsSnapshot.video_id
    )
    if channel_id is not None:
        stmt = stmt.where(Video.channel_id == channel_id)
    if since is not None:
        stmt = stmt.where(AnalyticsSnapshot.snapshot_at >= ensure_utc(since))
    stmt = stmt.order_by(AnalyticsSnapshot.snapshot_at)

    latest: dict[tuple[UUID, Platform], tuple[AnalyticsSnapshot, Video]] = {}
    for snapshot, video in session.execute(stmt).all():
        latest[(video.id, Platform(snapshot.platform))] = (snapshot, video)

    publish_times: dict[tuple[UUID, Platform], datetime] = {}
    job_ids = {video.job_id for _, video in latest.values()}
    if job_ids:
        logs = session.scalars(
            select(PublishLog).where(PublishLog.job_id.in_(job_ids))
        ).all()
        for log in logs:
            key = (log.job_id, Platform(log.platform))
            at = ensure_utc(log.published_at or log.created_at)
            if key not in publish_times or at < publish_times[key]:
                publish_times[key] = at

    performances: list[Performance] = []
    for (video_id, platform), (snapshot, video) in latest.items():
        performances.append(
            Performance(
                video_id=video_id,
                channel_id=video.channel_id,
                platform=platform,
                published_at=publish_times.get((video.job_id, platform)),
                snapshot_at=ensure_utc(snapshot.snapshot_at),
                views=snapshot.views,
                watch_time_seconds=snapshot.watch_time_seconds,
                likes=snapshot.likes,
                comments=snapshot.comments,
                ctr=snapshot.ctr,
                metadata=dict(video.metadata_ or {}),
            )
        )
    performances.sort(key=lambda item: (item.snapshot_at, str(item.video_id)))
    return performances


def rank_groups(
    performances: Iterable[Performance], dimension: str
) -> list[GroupMetrics]:
    """Aggregate performances by one dimension and rank them."""
    groups: dict[str, list[Performance]] = defaultdict(list)
    for performance in performances:
        value = dimension_value(performance, dimension)
        if value is not None:
            groups[value].append(performance)

    ranked: list[GroupMetrics] = []
    for value, items in groups.items():
        count = len(items)
        ranked.append(
            GroupMetrics(
                value=value,
                sample_size=count,
                avg_views=round(sum(item.views for item in items) / count, 1),
                avg_watch_time_seconds=round(
                    sum(item.watch_time_seconds for item in items) / count, 1
                ),
                avg_ctr=round(sum(item.ctr for item in items) / count, 4),
                avg_engagement_rate=round(
                    sum(item.engagement_rate for item in items) / count, 4
                ),
                score=round(sum(item.score for item in items) / count, 1),
            )
        )
    ranked.sort(key=lambda group: (-group.score, -group.avg_views, group.value))
    return ranked


def recommendations(
    ranked: Mapping[str, list[GroupMetrics]], sample_size: int
) -> list[str]:
    """Short, data-backed suggestions for the Gatherer/Creator."""
    if sample_size == 0:
        return [
            "No snapshots yet: publish videos and wait for the 1h/24h/7d collection windows."
        ]
    result: list[str] = []
    if sample_size < 3:
        result.append(
            f"Small sample ({sample_size} videos): treat these rankings as directional, not conclusive."
        )
    for dimension, groups in ranked.items():
        if not groups:
            continue
        label = dimension.replace("_", " ")
        best = groups[0]
        result.append(
            f"Best {label}: '{best.value}' averages {best.avg_views:,.0f} views "
            f"and {best.avg_engagement_rate:.1%} engagement (n={best.sample_size})."
        )
        if len(groups) > 1:
            worst = groups[-1]
            if worst.value != best.value and worst.avg_views < best.avg_views:
                result.append(
                    f"Underperforming {label}: '{worst.value}' averages "
                    f"{worst.avg_views:,.0f} views."
                )
    return result[:6]


def build_channel_insights(
    session: Session,
    channel_id: UUID,
    *,
    now: datetime | None = None,
    since: datetime | None = None,
) -> ChannelInsights:
    """Compute the learning-loop payload for one channel."""
    generated_at = ensure_utc(now or utcnow())
    performances = channel_performances(session, channel_id, since=since)
    ranked = {dimension: rank_groups(performances, dimension) for dimension in DIMENSIONS}
    window_days = (
        max(0, round((generated_at - ensure_utc(since)).total_seconds() / 86400))
        if since is not None
        else None
    )

    def best(dimension: str) -> str | None:
        groups = ranked[dimension]
        return groups[0].value if groups else None

    return ChannelInsights(
        channel_id=str(channel_id),
        generated_at=generated_at,
        sample_size=len(performances),
        window_days=window_days,
        ranked_topics=ranked["topic_type"],
        ranked_hooks=ranked["hook_style"],
        ranked_lengths=ranked["length_bucket"],
        ranked_publish_hours=ranked["publish_hour"],
        best_topic=best("topic_type"),
        best_hook=best("hook_style"),
        best_length=best("length_bucket"),
        best_publish_hour=best("publish_hour"),
        recommendations=recommendations(ranked, len(performances)),
    )


def write_channel_insights(
    session: Session,
    storage: HandoffStorage,
    *,
    now: datetime | None = None,
    channel_ids: Iterable[UUID] | None = None,
    prefix: str = "insights",
) -> list[str]:
    """Write ``insights/<channel_id>.json`` for every (selected) channel.

    Returns the storage keys. The Gatherer reads them with
    ``shared.handoff.read_json(storage, f"insights/{channel_id}.json")``.
    """
    stmt = select(Channel).order_by(Channel.name)
    if channel_ids is not None:
        stmt = stmt.where(Channel.id.in_(list(channel_ids)))
    channels = session.scalars(stmt).all()

    keys: list[str] = []
    for channel in channels:
        payload = build_channel_insights(session, channel.id, now=now)
        key = f"{prefix}/{channel.id}.json"
        write_json(storage, key, payload.model_dump(mode="json"))
        keys.append(key)
    return keys
