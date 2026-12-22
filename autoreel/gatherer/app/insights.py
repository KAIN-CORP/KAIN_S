"""Learning-loop input: read ``insights/<channel_id>.json`` from handoff storage.

The Analytics service (P9) writes per-channel performance insights. The
Gatherer only reads that file -- no database schema change -- and turns it into
small, bounded score adjustments.

Accepted payload shape (all keys optional; unknown keys are ignored)::

    {
      "topic_boosts": {"roanoke": 6, "lost colony": 4},
      "avoid_topics": ["celebrity gossip"],
      "format_multipliers": {"short": 1.05},
      "top_topics": ["roanoke"],          # convenience alias -> +5 each
      "top_formats": ["short"]           # convenience alias -> x1.05
    }
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from uuid import UUID

from shared.storage import HandoffStorage

from app.text import token_set

INSIGHTS_PREFIX = "insights"
_ALIAS_BOOST = 5.0
_ALIAS_MULTIPLIER = 1.05
_AVOID_PENALTY = 15.0
_MAX_ADJUSTMENT = 20.0


def insights_key(channel_id: UUID | str) -> str:
    return f"{INSIGHTS_PREFIX}/{channel_id}.json"


@dataclass(frozen=True, slots=True)
class ChannelInsights:
    """Performance-driven nudges applied on top of the base score."""

    topic_boosts: dict[str, float] = field(default_factory=dict)
    avoid_topics: tuple[str, ...] = ()
    format_multipliers: dict[str, float] = field(default_factory=dict)

    @classmethod
    def from_payload(cls, payload: dict) -> "ChannelInsights":
        boosts = {
            str(key): float(value)
            for key, value in dict(payload.get("topic_boosts") or {}).items()
        }
        for topic in payload.get("top_topics") or []:
            boosts.setdefault(str(topic), _ALIAS_BOOST)
        multipliers = {
            str(key): float(value)
            for key, value in dict(payload.get("format_multipliers") or {}).items()
        }
        for fmt in payload.get("top_formats") or []:
            multipliers.setdefault(str(fmt), _ALIAS_MULTIPLIER)
        avoid = tuple(str(topic) for topic in payload.get("avoid_topics") or [])
        return cls(topic_boosts=boosts, avoid_topics=avoid, format_multipliers=multipliers)

    def score_adjustment(self, tokens: set[str]) -> float:
        """Bounded additive adjustment for one item's token set."""
        adjustment = 0.0
        for topic, boost in self.topic_boosts.items():
            if token_set(topic) & tokens:
                adjustment += boost
        for topic in self.avoid_topics:
            if token_set(topic) & tokens:
                adjustment -= _AVOID_PENALTY
        return max(-_MAX_ADJUSTMENT, min(_MAX_ADJUSTMENT, adjustment))

    def format_multiplier(self, video_format: str) -> float:
        """Multiplier for a format (clamped to sane bounds)."""
        value = self.format_multipliers.get(video_format, 1.0)
        return max(0.5, min(1.5, value))


def load_insights(storage: HandoffStorage, channel_id: UUID | str) -> ChannelInsights | None:
    """Read the Analytics insights file when it exists; ``None`` otherwise."""
    key = insights_key(channel_id)
    if not storage.exists(key):
        return None
    try:
        payload = json.loads(storage.read_bytes(key).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    return ChannelInsights.from_payload(payload)
