"""Source abstraction: every research source returns normalised ``RawItem``s."""

from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import AsyncIterator, Protocol

import httpx

from shared.db.models import Channel


@dataclass(frozen=True, slots=True)
class RawItem:
    """One unverified item collected from a source."""

    title: str
    url: str
    source: str
    summary: str = ""
    published_at: datetime | None = None
    engagement: int = 0
    query: str = ""

    def text(self) -> str:
        return f"{self.title} {self.summary}".strip()


class Source(Protocol):
    """Anything that can collect raw items for a channel."""

    name: str

    async def collect(self, channel: Channel) -> list[RawItem]: ...


class HTTPSource:
    """Base for sources that talk HTTP with an injectable async client."""

    name = "http"

    def __init__(self, *, client: httpx.AsyncClient | None = None, timeout: float = 20.0) -> None:
        self._client = client
        self._timeout = timeout

    @asynccontextmanager
    async def http(self) -> AsyncIterator[httpx.AsyncClient]:
        if self._client is not None:
            yield self._client
            return
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            yield client


def ensure_utc(value: datetime | None) -> datetime | None:
    """Normalise a parsed timestamp to timezone-aware UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def parse_iso_datetime(value: str | None) -> datetime | None:
    """Parse an ISO-8601 timestamp (``Z`` accepted) into aware UTC."""
    if not value:
        return None
    try:
        return ensure_utc(datetime.fromisoformat(value.replace("Z", "+00:00")))
    except ValueError:
        return None


def channel_schedule(channel: Channel) -> dict:
    """The channel's source configuration (never ``None``)."""
    return dict(channel.posting_schedule or {})


def nested_sources(channel: Channel) -> dict:
    """The optional ``posting_schedule.sources`` mapping, when it is a dict."""
    sources = channel_schedule(channel).get("sources")
    return sources if isinstance(sources, dict) else {}


def channel_queries(channel: Channel) -> list[str]:
    """Search queries configured for a channel, defaulting to its niche."""
    schedule = channel_schedule(channel)
    configured = schedule.get("queries") or nested_sources(channel).get("queries") or []
    queries = [str(query).strip() for query in configured if str(query).strip()]
    return queries or ([channel.niche] if channel.niche else [])


@dataclass(slots=True)
class CollectReport:
    """Aggregate of one collection pass (used for logging/tests)."""

    items: list[RawItem] = field(default_factory=list)
    failures: dict[str, str] = field(default_factory=dict)
