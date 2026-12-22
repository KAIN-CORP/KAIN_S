"""SCORE: weights, bounds, ordering and insight adjustments."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from shared.db.models import Channel

from app.insights import ChannelInsights
from app.scoring import WEIGHTS, score_item, score_items
from app.sources.base import RawItem

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)


def make_channel(**overrides) -> Channel:
    values = {
        "name": "Mystery Desk",
        "niche": "mysteries",
        "audience": "curious viewers",
        "tone": "calm",
        "banned_topics": [],
        "posting_schedule": {},
    }
    values.update(overrides)
    return Channel(**values)


def make_item(**overrides) -> RawItem:
    values = {
        "title": "Lost colony mystery deepens after a new archaeological dig",
        "url": "https://news.example.com/lost-colony",
        "source": "mock",
        "summary": "A summary of the find.",
        "published_at": NOW - timedelta(hours=2),
        "engagement": 500,
        "query": "mysteries",
    }
    values.update(overrides)
    return RawItem(**values)


def test_weights_documented_and_normalised() -> None:
    assert abs(sum(WEIGHTS.values()) - 1.0) < 1e-9
    assert set(WEIGHTS) == {
        "trend_velocity",
        "search_demand",
        "competition",
        "freshness",
        "story_strength",
        "monetization_safety",
        "legal_risk",
        "channel_fit",
    }


def test_score_is_bounded() -> None:
    item = make_item()
    scored = score_item(item, make_channel(), now=NOW)
    assert 0.0 <= scored.total <= 100.0
    assert all(0.0 <= value <= 100.0 for value in scored.breakdown.as_dict().values())


def test_fresh_high_engagement_outranks_stale_quiet() -> None:
    channel = make_channel()
    fresh = make_item(url="https://a.example.com/1", engagement=2000, published_at=NOW - timedelta(hours=1))
    stale = make_item(
        url="https://b.example.com/2",
        engagement=0,
        published_at=NOW - timedelta(days=30),
    )
    ranked = score_items([stale, fresh], channel, now=NOW)
    assert ranked[0].item.url == fresh.url
    assert ranked[0].breakdown.freshness > ranked[1].breakdown.freshness


def test_banned_topic_zeroes_channel_fit() -> None:
    channel = make_channel(banned_topics=["celebrity gossip"])
    item = make_item(title="Celebrity gossip roundup", summary="")
    scored = score_item(item, channel, now=NOW)
    assert scored.breakdown.channel_fit == 0.0
    assert "matches a banned topic" in scored.breakdown.reasons


def test_sensitive_topic_lowers_monetization_safety() -> None:
    channel = make_channel()
    neutral = score_item(make_item(title="Mystery of the old lighthouse", summary=""), channel, now=NOW)
    violent = score_item(
        make_item(title="Murder mystery: the violent killing", summary="war and death"),
        channel,
        now=NOW,
    )
    assert violent.breakdown.monetization_safety < neutral.breakdown.monetization_safety


def test_legal_risk_lowers_component() -> None:
    channel = make_channel()
    neutral = score_item(make_item(title="Mystery of the old lighthouse", summary=""), channel, now=NOW)
    risky = score_item(
        make_item(title="Accused fraud scam exposed by lawsuit", summary="the alleged criminal"),
        channel,
        now=NOW,
    )
    assert risky.breakdown.legal_risk < neutral.breakdown.legal_risk


def test_insight_boost_increases_total() -> None:
    channel = make_channel()
    item = make_item()
    base = score_item(item, channel, now=NOW)
    boosted = score_item(item, channel, now=NOW, insights=ChannelInsights(topic_boosts={"lost colony": 10}))
    assert boosted.total > base.total
    assert any("insight adjustment" in reason for reason in boosted.breakdown.reasons)


def test_avoid_topic_penalises() -> None:
    channel = make_channel()
    item = make_item()
    base = score_item(item, channel, now=NOW)
    avoided = score_item(item, channel, now=NOW, insights=ChannelInsights(avoid_topics=["lost colony"]))
    assert avoided.total < base.total


def test_duplicate_coverage_lowers_competition() -> None:
    channel = make_channel()
    first = make_item(url="https://a.example.com/1")
    second = make_item(url="https://b.example.com/2")
    ranked = score_items([first, second], channel, now=NOW)
    assert all(scored.breakdown.competition < 100 for scored in ranked)
