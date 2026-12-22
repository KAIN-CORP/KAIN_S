"""YouTube/web search through the shared ``ResearchProvider`` interface."""

from __future__ import annotations

from shared.db.models import Channel
from shared.providers.base import ResearchProvider

from app.sources.base import RawItem, channel_queries


class ResearchSearchSource:
    """Adapts any shared research provider into a Gatherer source."""

    name = "research"

    def __init__(
        self,
        provider: ResearchProvider,
        queries: list[str] | None = None,
        *,
        limit: int = 10,
    ) -> None:
        self.provider = provider
        self.queries = list(queries or [])
        self.limit = limit

    async def collect(self, channel: Channel) -> list[RawItem]:
        queries = self.queries or channel_queries(channel)
        items: list[RawItem] = []
        for query in queries:
            results = await self.provider.search(query, limit=self.limit)
            for result in results:
                items.append(
                    RawItem(
                        title=result.title,
                        url=result.url,
                        source=f"research:{self.provider.name}",
                        summary=result.snippet,
                        published_at=result.published_at,
                        query=query,
                    )
                )
        return items
