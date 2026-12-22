"""Hacker News stories via the public Algolia API."""

from __future__ import annotations

from shared.db.models import Channel

from app.sources.base import HTTPSource, RawItem, channel_queries, parse_iso_datetime


class HackerNewsSource(HTTPSource):
    """Searches HN stories for the channel's queries."""

    name = "hacker_news"
    API_URL = "https://hn.algolia.com/api/v1/search"

    def __init__(
        self,
        queries: list[str] | None = None,
        *,
        client=None,
        limit: int = 20,
        timeout: float = 20.0,
    ) -> None:
        super().__init__(client=client, timeout=timeout)
        self.queries = list(queries or [])
        self.limit = limit

    async def collect(self, channel: Channel) -> list[RawItem]:
        queries = self.queries or channel_queries(channel)
        items: list[RawItem] = []
        async with self.http() as client:
            for query in queries:
                response = await client.get(
                    self.API_URL,
                    params={"query": query, "tags": "story", "hitsPerPage": self.limit},
                )
                response.raise_for_status()
                for hit in response.json().get("hits", []):
                    title = (hit.get("title") or "").strip()
                    if not title:
                        continue
                    object_id = hit.get("objectID")
                    url = (hit.get("url") or "").strip() or (
                        f"https://news.ycombinator.com/item?id={object_id}" if object_id else ""
                    )
                    if not url:
                        continue
                    items.append(
                        RawItem(
                            title=title,
                            url=url,
                            source=self.name,
                            summary=(hit.get("story_text") or "")[:500],
                            published_at=parse_iso_datetime(hit.get("created_at")),
                            engagement=int(hit.get("points") or 0),
                            query=query,
                        )
                    )
        return items
