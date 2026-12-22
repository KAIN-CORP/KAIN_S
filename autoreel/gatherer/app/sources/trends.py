"""Google Trends as a pluggable provider -- never scraped.

A real provider (official API, a licensed data vendor, or an operator-supplied
client) implements :class:`TrendsProvider`. The default is a deterministic mock
so the pipeline runs offline; wiring a live provider is a configuration change,
not a code change in the Gatherer.
"""

from __future__ import annotations

from typing import Mapping, Protocol
from urllib.parse import quote_plus

from shared.db.models import Channel

from app.sources.base import RawItem, channel_queries


class TrendsProvider(Protocol):
    """Supplies a 0-100 interest score for a keyword."""

    name: str

    async def interest(self, keyword: str) -> float | None: ...


class MockTrendsProvider:
    """Deterministic interest lookup for tests and offline development."""

    name = "mock"

    def __init__(self, scores: Mapping[str, float] | None = None, default: float = 50.0) -> None:
        self.scores = {key.lower(): float(value) for key, value in (scores or {}).items()}
        self.default = float(default)
        self.calls: list[str] = []

    async def interest(self, keyword: str) -> float | None:
        self.calls.append(keyword)
        lowered = keyword.lower()
        for key, score in self.scores.items():
            if key in lowered:
                return max(0.0, min(100.0, score))
        return max(0.0, min(100.0, self.default))


class GoogleTrendsSource:
    """Turns trend-provider interest into raw research items."""

    name = "google_trends"

    def __init__(self, provider: TrendsProvider, queries: list[str] | None = None) -> None:
        self.provider = provider
        self.queries = list(queries or [])

    async def collect(self, channel: Channel) -> list[RawItem]:
        queries = self.queries or channel_queries(channel)
        items: list[RawItem] = []
        for query in queries:
            value = await self.provider.interest(query)
            if value is None:
                continue
            items.append(
                RawItem(
                    title=f"Rising search interest: {query}",
                    url=f"https://trends.google.com/trends/explore?q={quote_plus(query)}",
                    source=self.name,
                    summary=f"Interest score {value:.0f}/100 reported by the trends provider.",
                    engagement=int(value),
                    query=query,
                )
            )
        return items
