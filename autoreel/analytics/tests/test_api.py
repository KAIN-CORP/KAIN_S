"""API: collect (sync), channel insights, weekly report, health."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from tests.factories import NOW, add_snapshot, make_channel, make_published_video


def test_healthz(client) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "analytics"}


def test_collect_endpoint_is_idempotent(client, db) -> None:
    channel = make_channel(db)
    make_published_video(
        db,
        channel,
        published_at=datetime.now(timezone.utc) - timedelta(days=2),
    )

    first = client.post("/api/v1/analytics/collect?sync=true")
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["queued"] is False
    assert body["snapshots_created"] == 2
    assert body["errors"] == []

    second = client.post("/api/v1/analytics/collect?sync=true")
    assert second.status_code == 200
    assert second.json()["snapshots_created"] == 0
    assert second.json()["snapshots_skipped"] == 2


def test_channel_insights_endpoint(client, db) -> None:
    channel = make_channel(db)
    video, _ = make_published_video(
        db,
        channel,
        published_at=NOW - timedelta(days=2),
        metadata={"topic_type": "mystery", "hook_style": "question"},
    )
    add_snapshot(db, video, views=1234, likes=10, comments=2, ctr=0.05)

    response = client.get(f"/api/v1/analytics/channels/{channel.id}/insights")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["channel_id"] == str(channel.id)
    assert payload["sample_size"] == 1
    assert payload["ranked_topics"][0]["value"] == "mystery"
    assert payload["best_hook"] == "question"


def test_channel_insights_unknown_channel_returns_404(client) -> None:
    response = client.get(f"/api/v1/analytics/channels/{uuid4()}/insights")
    assert response.status_code == 404


def test_weekly_report_endpoint_json_and_markdown(client, db) -> None:
    channel = make_channel(db)
    video, _ = make_published_video(
        db,
        channel,
        published_at=datetime.now(timezone.utc) - timedelta(days=2),
        metadata={"title": "Recent hit", "topic_type": "mystery", "hook_style": "question"},
    )
    add_snapshot(
        db,
        video,
        views=5_000,
        likes=100,
        comments=10,
        ctr=0.04,
        snapshot_at=datetime.now(timezone.utc) - timedelta(hours=1),
    )

    response = client.get("/api/v1/analytics/weekly-report")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["kind"] == "weekly_report"
    assert payload["totals"]["views"] == 5_000
    assert payload["top_videos"][0]["title"] == "Recent hit"

    markdown = client.get("/api/v1/analytics/weekly-report?format=md")
    assert markdown.status_code == 200
    assert markdown.headers["content-type"].startswith("text/plain")
    assert markdown.text.startswith("# AutoReel weekly report")


def test_weekly_report_rejects_unknown_format(client) -> None:
    response = client.get("/api/v1/analytics/weekly-report?format=pdf")
    assert response.status_code == 422
