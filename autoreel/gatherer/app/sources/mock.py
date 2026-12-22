"""Deterministic in-memory source for tests and local demos."""

from __future__ import annotations

from shared.db.models import Channel

from app.sources.base import RawItem


class MockSource:
    """Returns fixed raw items and records which channels were collected."""

    name = "mock"

    def __init__(self, items: list[RawItem] | None = None) -> None:
        self.items = list(items or [])
        self.calls: list[Channel] = []

    async def collect(self, channel: Channel) -> list[RawItem]:
        self.calls.append(channel)
        return list(self.items)
