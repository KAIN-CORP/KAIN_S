"""Reddit public JSON search (no OAuth, no scraping of HTML)."""

from __future__ import annotations

from datetime import datetime, timezone

from shared.db.models import Channel

from app.sources.base import HTTPSource, RawItem, channel_queries, channel_schedule, nested_sources


class RedditSource(HTTPSource):
    """Searches configured subreddits through ``/r/<sub>/search.json``."""

    name = "reddit"
    BASE_URL = "https://www.reddit.com"
    USER_AGENT = "AutoReel-Gatherer/0.1 (research agent)"

    def __init__(
        self,
        subreddits: list[str] | None = None,
        queries: list[str] | None = None,
        *,
        client=None,
        limit: int = 20,
        timeout: float = 20.0,
    ) -> None:
        super().__init__(client=client, timeout=timeout)
        self.subreddits = list(subreddits or [])
        self.queries = list(queries or [])
        self.limit = limit

    def _subreddits(self, channel: Channel) -> list[str]:
        if self.subreddits:
            return self.subreddits
        configured = channel_schedule(channel).get("subreddits") or nested_sources(channel).get("subreddits") or []
        return [str(sub).lstrip("r/") for sub in configured if str(sub).strip()]

    async def collect(self, channel: Channel) -> list[RawItem]:
        subreddits = self._subreddits(channel)
        if not subreddits:
            return []
        queries = self.queries or channel_queries(channel)
        query = queries[0] if queries else ""
        items: list[RawItem] = []
        async with self.http() as client:
            for subreddit in subreddits:
                response = await client.get(
                    f"{self.BASE_URL}/r/{subreddit}/search.json",
                    params={
                        "q": query,
                        "restrict_sr": "1",
                        "sort": "hot",
                        "limit": self.limit,
                        "raw_json": 1,
                    },
                    headers={"User-Agent": self.USER_AGENT},
                )
                response.raise_for_status()
                children = response.json().get("data", {}).get("children", [])
                for child in children:
                    data = child.get("data", {})
                    title = (data.get("title") or "").strip()
                    permalink = data.get("permalink") or ""
                    if not title or not permalink:
                        continue
                    created = data.get("created_utc")
                    items.append(
                        RawItem(
                            title=title,
                            url=f"{self.BASE_URL}{permalink}",
                            source=self.name,
                            summary=(data.get("selftext") or "")[:500],
                            published_at=(
                                datetime.fromtimestamp(float(created), tz=timezone.utc)
                                if created is not None
                                else None
                            ),
                            engagement=int(data.get("score") or 0),
                            query=query,
                        )
                    )
        return items
