"""Weekly report: contents, JSON/Markdown files and rendering."""

from __future__ import annotations

from datetime import timedelta

from app.report import build_weekly_report, render_markdown, write_weekly_report
from app.schemas import WeeklyReport
from shared.handoff import read_json
from tests.factories import NOW, add_snapshot, make_channel, make_published_video


def _seed(db):
    channel = make_channel(db, name="Mystery Channel")

    best, _ = make_published_video(
        db,
        channel,
        published_at=NOW - timedelta(days=2),
        metadata={
            "title": "The vanishing ship",
            "topic_type": "mystery",
            "hook_style": "question",
            "length_bucket": "30-60s",
        },
    )
    add_snapshot(
        db,
        best,
        views=10_000,
        watch_time_seconds=30_000,
        likes=500,
        comments=50,
        ctr=0.08,
        snapshot_at=NOW - timedelta(days=1),
    )

    runner_up, _ = make_published_video(
        db,
        channel,
        published_at=NOW - timedelta(days=1),
        metadata={
            "title": "Haunted lighthouse",
            "topic_type": "true crime",
            "hook_style": "shock",
            "length_bucket": "60-180s",
        },
    )
    add_snapshot(
        db,
        runner_up,
        views=2_000,
        watch_time_seconds=4_000,
        likes=60,
        comments=6,
        ctr=0.03,
        snapshot_at=NOW - timedelta(hours=12),
    )

    # Older than the weekly window: must not appear in the report.
    old, _ = make_published_video(
        db,
        channel,
        published_at=NOW - timedelta(days=30),
        metadata={"title": "Old news", "topic_type": "mystery"},
    )
    add_snapshot(db, old, views=99_999, snapshot_at=NOW - timedelta(days=29))
    return channel


def test_weekly_report_contents(db) -> None:
    channel = _seed(db)

    report = build_weekly_report(db, now=NOW)

    assert report.kind == "weekly_report"
    assert report.totals.videos == 2
    assert report.totals.views == 12_000
    assert report.totals.likes == 560
    assert report.totals.comments == 56
    assert [video.title for video in report.top_videos] == [
        "The vanishing ship",
        "Haunted lighthouse",
    ]
    assert report.top_videos[0].views == 10_000
    assert report.channels[0].channel_id == str(channel.id)
    assert report.channels[0].name == "Mystery Channel"
    assert report.channels[0].views == 12_000
    assert report.best_hook is not None and report.best_hook.value == "question"
    assert report.best_topic is not None and report.best_topic.value == "mystery"
    assert report.best_length is not None and report.best_length.value == "30-60s"
    assert report.recommendations


def test_weekly_report_files_are_written(db, storage) -> None:
    _seed(db)

    files = write_weekly_report(db, storage, now=NOW)

    assert files.json_key == "reports/weekly-2026-12-13.json"
    assert files.markdown_key == "reports/weekly-2026-12-13.md"
    assert storage.exists(files.json_key)
    assert storage.exists(files.markdown_key)

    payload = read_json(storage, files.json_key)
    report = WeeklyReport.model_validate(payload)
    assert report.totals.views == 12_000
    assert report.top_videos[0].title == "The vanishing ship"

    markdown = storage.read_bytes(files.markdown_key).decode("utf-8")
    assert markdown.startswith("# AutoReel weekly report - 2026-12-13")
    assert "## Totals" in markdown
    assert "## Top videos" in markdown
    assert "## Recommendations" in markdown
    assert "The vanishing ship" in markdown


def test_empty_week_renders_placeholders(db) -> None:
    report = build_weekly_report(db, now=NOW)
    assert report.totals.videos == 0
    assert report.top_videos == []
    assert report.best_hook is None
    markdown = render_markdown(report)
    assert "_no snapshots this week_" in markdown
    assert "no data yet" in markdown
