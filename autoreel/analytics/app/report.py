"""Weekly report: JSON payload plus a human-readable Markdown summary.

Both files land in handoff storage as ``reports/weekly-<YYYY-MM-DD>.json`` and
``reports/weekly-<YYYY-MM-DD>.md``. The report covers snapshots whose window
marker (``snapshot_at``) falls inside the last seven days.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.insights import (
    DIMENSIONS,
    Performance,
    channel_performances,
    rank_groups,
    recommendations,
)
from app.schemas import (
    ChannelSummary,
    GroupMetrics,
    ReportTotals,
    TopVideo,
    WeeklyReport,
)
from app.timeutils import ensure_utc, utcnow
from shared.db.models import Channel
from shared.handoff import write_json
from shared.storage import HandoffStorage

WEEK = timedelta(days=7)


def _title(performance: Performance) -> str:
    metadata = performance.metadata
    for key in ("title", "topic", "topic_type"):
        value = metadata.get(key)
        if value:
            return str(value)
    return f"video {str(performance.video_id)[:8]}"


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def build_weekly_report(session: Session, *, now: datetime | None = None) -> WeeklyReport:
    """Aggregate the last seven days of snapshots across all channels."""
    generated_at = ensure_utc(now or utcnow())
    week_start = generated_at - WEEK
    performances = channel_performances(session, since=week_start)
    channel_names = {
        channel.id: channel.name for channel in session.scalars(select(Channel)).all()
    }

    totals = ReportTotals(
        videos=len(performances),
        views=sum(item.views for item in performances),
        watch_time_seconds=round(sum(item.watch_time_seconds for item in performances), 1),
        likes=sum(item.likes for item in performances),
        comments=sum(item.comments for item in performances),
        avg_ctr=round(_mean([item.ctr for item in performances]), 4),
        avg_engagement_rate=round(_mean([item.engagement_rate for item in performances]), 4),
    )

    by_channel: dict[UUID, list[Performance]] = defaultdict(list)
    for performance in performances:
        by_channel[performance.channel_id].append(performance)
    channels = [
        ChannelSummary(
            channel_id=str(channel_id),
            name=channel_names.get(channel_id, ""),
            sample_size=len(items),
            views=sum(item.views for item in items),
            avg_ctr=round(_mean([item.ctr for item in items]), 4),
            avg_engagement_rate=round(_mean([item.engagement_rate for item in items]), 4),
        )
        for channel_id, items in by_channel.items()
    ]
    channels.sort(key=lambda summary: (-summary.views, summary.name))

    top_videos = [
        TopVideo(
            video_id=str(performance.video_id),
            channel_id=str(performance.channel_id),
            platform=performance.platform.value,
            title=_title(performance),
            views=performance.views,
            watch_time_seconds=performance.watch_time_seconds,
            likes=performance.likes,
            comments=performance.comments,
            ctr=performance.ctr,
            engagement_rate=performance.engagement_rate,
            score=performance.score,
        )
        for performance in sorted(
            performances, key=lambda item: (-item.score, -item.views, str(item.video_id))
        )[:5]
    ]

    ranked = {dimension: rank_groups(performances, dimension) for dimension in DIMENSIONS}

    def best(dimension: str) -> GroupMetrics | None:
        groups = ranked[dimension]
        return groups[0] if groups else None

    return WeeklyReport(
        generated_at=generated_at,
        week_start=week_start,
        week_end=generated_at,
        totals=totals,
        channels=channels,
        top_videos=top_videos,
        best_hook=best("hook_style"),
        best_topic=best("topic_type"),
        best_length=best("length_bucket"),
        best_publish_hour=best("publish_hour"),
        recommendations=recommendations(ranked, len(performances)),
    )


def render_markdown(report: WeeklyReport) -> str:
    """Human-readable summary with totals, top videos and recommendations."""
    lines = [
        f"# AutoReel weekly report - {report.generated_at.date().isoformat()}",
        "",
        f"Week: {report.week_start.date().isoformat()} -> {report.week_end.date().isoformat()} (UTC)",
        "",
        "## Totals",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Videos tracked | {report.totals.videos} |",
        f"| Views | {report.totals.views:,} |",
        f"| Watch time (hours) | {report.totals.watch_time_seconds / 3600:.1f} |",
        f"| Likes | {report.totals.likes:,} |",
        f"| Comments | {report.totals.comments:,} |",
        f"| Avg CTR | {report.totals.avg_ctr:.2%} |",
        f"| Avg engagement | {report.totals.avg_engagement_rate:.2%} |",
        "",
        "## Top videos",
        "",
        "| Video | Platform | Views | CTR | Engagement | Score |",
        "| --- | --- | ---: | ---: | ---: | ---: |",
    ]
    if report.top_videos:
        for video in report.top_videos:
            lines.append(
                f"| {video.title} | {video.platform} | {video.views:,} | "
                f"{video.ctr:.2%} | {video.engagement_rate:.2%} | {video.score:,.0f} |"
            )
    else:
        lines.append("| _no snapshots this week_ | | | | | |")

    lines += ["", "## What works", ""]
    best = (
        ("Hook", report.best_hook),
        ("Topic", report.best_topic),
        ("Length", report.best_length),
        ("Publish hour (UTC)", report.best_publish_hour),
    )
    for label, group in best:
        if group is None:
            lines.append(f"- **{label}:** no data yet")
        else:
            lines.append(
                f"- **{label}:** `{group.value}` - {group.avg_views:,.0f} avg views, "
                f"{group.avg_engagement_rate:.2%} engagement (n={group.sample_size})"
            )

    lines += ["", "## Channels", ""]
    if report.channels:
        for channel in report.channels:
            lines.append(
                f"- **{channel.name or channel.channel_id}:** {channel.views:,} views "
                f"across {channel.sample_size} videos, CTR {channel.avg_ctr:.2%}"
            )
    else:
        lines.append("- _no channel activity this week_")

    lines += ["", "## Recommendations", ""]
    if report.recommendations:
        lines.extend(f"- {item}" for item in report.recommendations)
    else:
        lines.append("- Keep collecting snapshots; no recommendation yet.")
    lines.append("")
    return "\n".join(lines)


@dataclass(frozen=True, slots=True)
class WeeklyReportFiles:
    report: WeeklyReport
    json_key: str
    markdown_key: str


def write_weekly_report(
    session: Session,
    storage: HandoffStorage,
    *,
    now: datetime | None = None,
    prefix: str = "reports",
) -> WeeklyReportFiles:
    """Build the report and persist both the JSON and Markdown versions."""
    report = build_weekly_report(session, now=now)
    date = report.generated_at.date().isoformat()
    json_key = f"{prefix}/weekly-{date}.json"
    markdown_key = f"{prefix}/weekly-{date}.md"
    write_json(storage, json_key, report.model_dump(mode="json"))
    storage.write_bytes(markdown_key, render_markdown(report).encode("utf-8"))
    return WeeklyReportFiles(report=report, json_key=json_key, markdown_key=markdown_key)
