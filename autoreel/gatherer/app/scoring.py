"""SCORE: rank raw research 0-100 with documented, testable weights.

Weights (sum = 1.0):

========================  ======  ============================================
component                 weight  meaning (higher is better)
========================  ======  ============================================
trend_velocity            0.18    engagement growth signal from the source
search_demand             0.15    corroboration across items + explicit query
competition               0.10    uniqueness vs near-duplicate coverage
freshness                 0.15    exponential decay of publication age
story_strength            0.12    headline/summary shape and hook markers
monetization_safety       0.12    advertiser-friendliness (sensitive topics)
legal_risk                0.10    inverse of defamation/privacy risk
channel_fit               0.08    niche/audience overlap, banned topics = 0
========================  ======  ============================================

Only :func:`score_items` touches the corpus (competition/corroboration); the
rest are per-item heuristics, which keeps the function pure and deterministic.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone

from shared.db.models import Channel

from app.insights import ChannelInsights
from app.keywords import LEGAL_RISK_TERMS, MONETIZATION_PENALTIES, matched_categories
from app.sources.base import RawItem
from app.text import clamp, jaccard, token_set

WEIGHTS: dict[str, float] = {
    "trend_velocity": 0.18,
    "search_demand": 0.15,
    "competition": 0.10,
    "freshness": 0.15,
    "story_strength": 0.12,
    "monetization_safety": 0.12,
    "legal_risk": 0.10,
    "channel_fit": 0.08,
}
assert abs(sum(WEIGHTS.values()) - 1.0) < 1e-9


@dataclass(frozen=True, slots=True)
class ScoreBreakdown:
    """Per-component 0-100 values plus a short human-readable rationale."""

    trend_velocity: float
    search_demand: float
    competition: float
    freshness: float
    story_strength: float
    monetization_safety: float
    legal_risk: float
    channel_fit: float
    reasons: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, float]:
        return {
            "trend_velocity": self.trend_velocity,
            "search_demand": self.search_demand,
            "competition": self.competition,
            "freshness": self.freshness,
            "story_strength": self.story_strength,
            "monetization_safety": self.monetization_safety,
            "legal_risk": self.legal_risk,
            "channel_fit": self.channel_fit,
        }


@dataclass(frozen=True, slots=True)
class ScoredItem:
    """A raw item with its weighted score."""

    item: RawItem
    total: float
    breakdown: ScoreBreakdown


def _age_hours(published_at: datetime | None, now: datetime) -> float | None:
    if published_at is None:
        return None
    published = published_at
    if published.tzinfo is None:
        published = published.replace(tzinfo=timezone.utc)
    return max(0.0, (now - published.astimezone(timezone.utc)).total_seconds() / 3600.0)


def _freshness(published_at: datetime | None, now: datetime) -> float:
    age = _age_hours(published_at, now)
    if age is None:
        return 50.0
    return clamp(100.0 * math.exp(-age / 72.0))


def _trend_velocity(item: RawItem, now: datetime) -> float:
    engagement = max(0, int(item.engagement or 0))
    velocity = 100.0 * math.log1p(engagement) / math.log1p(5000)
    age = _age_hours(item.published_at, now)
    if age is not None and age <= 24:
        velocity += 10.0
    return clamp(velocity)


def _story_strength(item: RawItem) -> float:
    title = (item.title or "").strip()
    length = len(title)
    if 40 <= length <= 110:
        score = 80.0
    elif length < 40:
        score = 40.0 + length
    else:
        score = max(30.0, 80.0 - (length - 110) * 0.5)
    lowered = title.lower()
    if "?" in title:
        score += 8.0
    if any(marker in lowered for marker in ("why", "how", "what", "secret", "mystery", "truth", "lost")):
        score += 8.0
    if item.summary:
        score += min(10.0, len(item.summary) / 50.0)
    return clamp(score)


def _monetization_safety(item: RawItem) -> float:
    score = 100.0
    for category in matched_categories(item.text()):
        score -= MONETIZATION_PENALTIES.get(category, 10.0)
    return clamp(score)


def _legal_risk(item: RawItem) -> float:
    tokens = token_set(item.text())
    risk = sum(penalty for term, penalty in LEGAL_RISK_TERMS.items() if term in tokens)
    return clamp(risk)


def _channel_fit(item: RawItem, channel: Channel, tokens: set[str]) -> tuple[float, bool]:
    banned = token_set(" ".join(channel.banned_topics or []))
    if banned & tokens:
        return 0.0, True
    niche = token_set(f"{channel.niche or ''} {channel.audience or ''}")
    if not niche:
        return 50.0, False
    overlap = len(niche & tokens) / len(niche)
    return clamp(30.0 + 70.0 * overlap), False


def score_items(
    items: list[RawItem],
    channel: Channel,
    *,
    now: datetime | None = None,
    insights: ChannelInsights | None = None,
) -> list[ScoredItem]:
    """Score every item and return them best-first. Pure and deterministic."""
    now = now or datetime.now(timezone.utc)
    token_sets = [token_set(item.text()) for item in items]
    corpus: Counter[str] = Counter(token for tokens in token_sets for token in tokens)
    scored: list[ScoredItem] = []

    for index, item in enumerate(items):
        tokens = token_sets[index]
        velocity = _trend_velocity(item, now)

        corroboration = (
            sum(1 for token in tokens if corpus[token] >= 2) / max(1, len(tokens))
        )
        demand = clamp(100.0 * corroboration + (20.0 if item.query else 0.0))

        max_overlap = max(
            (jaccard(tokens, other) for other_index, other in enumerate(token_sets) if other_index != index),
            default=0.0,
        )
        competition = clamp(100.0 * (1.0 - max_overlap))

        freshness = _freshness(item.published_at, now)
        story = _story_strength(item)
        monetization = _monetization_safety(item)
        legal_risk = _legal_risk(item)
        fit, banned = _channel_fit(item, channel, tokens)

        components = {
            "trend_velocity": velocity,
            "search_demand": demand,
            "competition": competition,
            "freshness": freshness,
            "story_strength": story,
            "monetization_safety": monetization,
            "legal_risk": 100.0 - legal_risk,
            "channel_fit": fit,
        }
        weighted = sum(WEIGHTS[name] * value for name, value in components.items())
        adjustment = insights.score_adjustment(tokens) if insights is not None else 0.0
        total = clamp(weighted + adjustment)

        reasons: list[str] = []
        if banned:
            reasons.append("matches a banned topic")
        if max_overlap >= 0.4:
            reasons.append(f"overlaps existing coverage ({max_overlap:.2f})")
        if _age_hours(item.published_at, now) is not None and _age_hours(item.published_at, now) <= 24:
            reasons.append("published in the last 24h")
        if adjustment:
            reasons.append(f"insight adjustment {adjustment:+.1f}")
        if legal_risk >= 20:
            reasons.append("legal-risk language")

        scored.append(
            ScoredItem(
                item=item,
                total=round(total, 2),
                breakdown=ScoreBreakdown(
                    trend_velocity=round(velocity, 2),
                    search_demand=round(demand, 2),
                    competition=round(competition, 2),
                    freshness=round(freshness, 2),
                    story_strength=round(story, 2),
                    monetization_safety=round(monetization, 2),
                    legal_risk=round(100.0 - legal_risk, 2),
                    channel_fit=round(fit, 2),
                    reasons=tuple(reasons),
                ),
            )
        )

    return sorted(scored, key=lambda scored_item: scored_item.total, reverse=True)


def score_item(
    item: RawItem,
    channel: Channel,
    *,
    now: datetime | None = None,
    insights: ChannelInsights | None = None,
) -> ScoredItem:
    """Convenience wrapper scoring a single item."""
    return score_items([item], channel, now=now, insights=insights)[0]
