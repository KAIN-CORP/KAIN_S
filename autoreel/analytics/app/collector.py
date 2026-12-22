"""Snapshot collector.

Window markers and idempotency
==============================
The ``analytics`` table has no window column, so the window is encoded in
``snapshot_at``: for a video published at ``P`` the 1h/24h/7d snapshots carry
``snapshot_at = P + window`` exactly. An existence query on
``(video_id, platform, snapshot_at)`` makes collection idempotent without a
schema change, and ``created_at`` still records when the row was actually
collected.

Source counters are cumulative, so a late run stores the latest values under
every window marker it missed (a ">= 1h" snapshot rather than an exact 1h
one). Insights always use the latest snapshot per video, so this never
double-counts a video.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.sources.base import AnalyticsSource
from app.timeutils import ensure_utc, utcnow
from shared.db.models import AnalyticsSnapshot, PublishLog, PublishStatus, Video
from shared.schemas.common import Platform


@dataclass(frozen=True, slots=True)
class AnalyticsWindow:
    """One snapshot window, identified by its name (``1h``) and duration."""

    name: str
    duration: timedelta


#: Default windows required by the product spec.
WINDOWS: tuple[AnalyticsWindow, ...] = (
    AnalyticsWindow("1h", timedelta(hours=1)),
    AnalyticsWindow("24h", timedelta(hours=24)),
    AnalyticsWindow("7d", timedelta(days=7)),
)

_UNIT_SECONDS = {"m": 60, "h": 3600, "d": 86400}


def parse_windows(names: Iterable[str] | str) -> tuple[AnalyticsWindow, ...]:
    """Parse ``"1h,24h,7d"`` (or ``["1h", "24h"]``) into windows."""
    if isinstance(names, str):
        names = names.split(",")
    windows: list[AnalyticsWindow] = []
    for name in names:
        token = str(name).strip().lower()
        if not token:
            continue
        match = re.fullmatch(r"(\d+)([mhd])", token)
        if not match:
            raise ValueError(
                f"Invalid analytics window {name!r}; expected forms like '1h', '24h' or '7d'"
            )
        amount = int(match.group(1))
        windows.append(
            AnalyticsWindow(token, timedelta(seconds=amount * _UNIT_SECONDS[match.group(2)]))
        )
    if not windows:
        raise ValueError("At least one analytics window is required")
    return tuple(windows)


def select_due_windows(
    published_at: datetime,
    now: datetime,
    windows: Sequence[AnalyticsWindow] = WINDOWS,
) -> list[AnalyticsWindow]:
    """Windows whose target time (publish time + window) has passed."""
    published = ensure_utc(published_at)
    current = ensure_utc(now)
    return [window for window in windows if published + window.duration <= current]


@dataclass
class CollectResult:
    """Outcome of one collector run."""

    videos_scanned: int = 0
    snapshots_created: int = 0
    snapshots_skipped: int = 0
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, object]:
        return {
            "videos_scanned": self.videos_scanned,
            "snapshots_created": self.snapshots_created,
            "snapshots_skipped": self.snapshots_skipped,
            "errors": list(self.errors),
        }


def published_video_pairs(session: Session) -> list[tuple[PublishLog, Video]]:
    """Published ``(PublishLog, Video)`` pairs with a URL, earliest post first.

    A video published to several platforms appears once per platform; if the
    same video/platform was logged twice, only the earliest publish wins.
    """
    stmt = (
        select(PublishLog, Video)
        .join(Video, Video.job_id == PublishLog.job_id)
        .where(PublishLog.status == PublishStatus.PUBLISHED)
    )
    pairs: dict[tuple[UUID, Platform], tuple[PublishLog, Video]] = {}
    for log, video in session.execute(stmt).all():
        if not log.url:
            continue
        key = (video.id, Platform(log.platform))
        published_at = ensure_utc(log.published_at or log.created_at)
        current = pairs.get(key)
        if current is None:
            pairs[key] = (log, video)
            continue
        current_at = ensure_utc(current[0].published_at or current[0].created_at)
        if published_at < current_at:
            pairs[key] = (log, video)
    return sorted(
        pairs.values(),
        key=lambda pair: ensure_utc(pair[0].published_at or pair[0].created_at),
    )


def _snapshot_exists(
    session: Session, video_id: UUID, platform: Platform, snapshot_at: datetime
) -> bool:
    stmt = (
        select(AnalyticsSnapshot.id)
        .where(
            AnalyticsSnapshot.video_id == video_id,
            AnalyticsSnapshot.platform == platform,
            AnalyticsSnapshot.snapshot_at == snapshot_at,
        )
        .limit(1)
    )
    return session.scalar(stmt) is not None


def collect_snapshots(
    session: Session,
    source_for: Callable[[Platform], AnalyticsSource],
    *,
    now: datetime | None = None,
    windows: Sequence[AnalyticsWindow] = WINDOWS,
) -> CollectResult:
    """Write every missing due snapshot and return a summary.

    Idempotent: rerunning at the same time creates no duplicate rows.
    """
    current = ensure_utc(now or utcnow())
    result = CollectResult()
    sources: dict[Platform, AnalyticsSource] = {}

    for log, video in published_video_pairs(session):
        published_at = ensure_utc(log.published_at or log.created_at)
        due = select_due_windows(published_at, current, windows)
        if not due:
            continue
        result.videos_scanned += 1
        platform = Platform(log.platform)
        source = sources.get(platform)
        if source is None:
            source = sources[platform] = source_for(platform)

        for window in due:
            marker = published_at + window.duration
            if _snapshot_exists(session, video.id, platform, marker):
                result.snapshots_skipped += 1
                continue
            try:
                metrics = source.fetch_video_metrics(url=log.url or "", published_at=published_at)
            except Exception as exc:  # noqa: BLE001 - one bad source must not stop the run
                result.errors.append(
                    f"video {video.id} {platform.value} {window.name}: {type(exc).__name__}: {exc}"
                )
                continue
            session.add(
                AnalyticsSnapshot(
                    video_id=video.id,
                    platform=platform,
                    views=metrics.views,
                    watch_time_seconds=metrics.watch_time_seconds,
                    likes=metrics.likes,
                    comments=metrics.comments,
                    ctr=metrics.ctr,
                    snapshot_at=marker,
                )
            )
            result.snapshots_created += 1

    session.commit()
    return result
