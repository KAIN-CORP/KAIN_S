"""Insights: ranking with synthetic data and the Gatherer-facing contract."""

from __future__ import annotations

from datetime import timedelta

from app.insights import build_channel_insights, write_channel_insights
from app.schemas import ChannelInsights
from shared.handoff import read_json
from tests.factories import NOW, add_snapshot, make_channel, make_published_video


def _seed_channel(db):
    channel = make_channel(db)

    best, _ = make_published_video(
        db,
        channel,
        published_at=NOW - timedelta(days=3),
        metadata={"topic_type": "mystery", "hook_style": "question", "length_bucket": "30-60s"},
    )
    add_snapshot(db, best, views=10_000, likes=500, comments=50, ctr=0.08)

    worst, _ = make_published_video(
        db,
        channel,
        published_at=NOW - timedelta(days=2),
        metadata={
            "topic_type": "true crime",
            "hook_style": "shock",
            "length_bucket": "60-180s",
        },
    )
    add_snapshot(db, worst, views=1_000, likes=20, comments=5, ctr=0.02)

    middle, _ = make_published_video(
        db,
        channel,
        published_at=NOW - timedelta(days=1),
        metadata={"topic_type": "mystery", "hook_style": "story", "length_bucket": "30-60s"},
    )
    add_snapshot(db, middle, views=5_000, likes=100, comments=10, ctr=0.05)
    return channel, best, worst, middle


def test_insight_ranking_with_synthetic_data(db) -> None:
    channel, *_ = _seed_channel(db)

    insights = build_channel_insights(db, channel.id, now=NOW)

    assert insights.sample_size == 3
    assert insights.channel_id == str(channel.id)
    assert insights.kind == "channel_insights"

    assert [group.value for group in insights.ranked_topics] == ["mystery", "true crime"]
    mystery = insights.ranked_topics[0]
    assert mystery.sample_size == 2
    assert mystery.avg_views == 7500.0
    assert mystery.score > insights.ranked_topics[1].score

    assert insights.best_hook == "question"
    assert [group.value for group in insights.ranked_hooks] == [
        "question",
        "story",
        "shock",
    ]
    assert insights.best_length == "30-60s"
    assert insights.best_topic == "mystery"
    assert insights.recommendations


def test_latest_snapshot_per_video_wins(db) -> None:
    channel = make_channel(db)
    video, _ = make_published_video(
        db, channel, metadata={"topic_type": "mystery", "hook_style": "question"}
    )
    add_snapshot(db, video, views=100, snapshot_at=NOW - timedelta(days=2))
    add_snapshot(db, video, views=1_000, snapshot_at=NOW - timedelta(days=1))

    performances = build_channel_insights(db, channel.id, now=NOW)
    assert performances.sample_size == 1
    assert performances.ranked_topics[0].avg_views == 1000.0


def test_length_bucket_is_derived_from_duration(db) -> None:
    channel = make_channel(db)
    video, _ = make_published_video(
        db, channel, metadata={"duration_seconds": 45, "hook_style": "question"}
    )
    add_snapshot(db, video, views=500)

    insights = build_channel_insights(db, channel.id, now=NOW)
    assert insights.best_length == "30-60s"


def test_window_days_is_reported_when_since_is_given(db) -> None:
    channel, *_ = _seed_channel(db)
    insights = build_channel_insights(
        db, channel.id, now=NOW, since=NOW - timedelta(days=7)
    )
    assert insights.window_days == 7


def test_rank_groups_ignores_unknown_dimension_values(db) -> None:
    channel = make_channel(db)
    video, _ = make_published_video(db, channel, metadata={})
    add_snapshot(db, video, views=500)
    performances = build_channel_insights(db, channel.id, now=NOW)
    assert performances.sample_size == 1
    assert performances.ranked_topics == []
    assert performances.best_topic is None


def test_insights_json_is_written_for_the_gatherer(db, storage) -> None:
    channel, *_ = _seed_channel(db)

    keys = write_channel_insights(db, storage, now=NOW)

    expected_key = f"insights/{channel.id}.json"
    assert keys == [expected_key]
    assert storage.exists(expected_key)

    # Exactly how the Gatherer reads the learning-loop contract.
    payload = read_json(storage, expected_key)
    contract = ChannelInsights.model_validate(payload)
    assert contract.kind == "channel_insights"
    assert contract.schema_version == 1
    assert contract.channel_id == str(channel.id)
    assert contract.sample_size == 3
    assert contract.ranked_topics[0].value == "mystery"
    assert contract.best_hook == "question"
    assert contract.generated_at == NOW
