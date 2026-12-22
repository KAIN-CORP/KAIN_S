"""Wikipedia search via the public MediaWiki API."""

from __future__ import annotations

import html
import re
from urllib.parse import quote

from shared.db.models import Channel

from app.sources.base import HTTPSource, RawItem, channel_queries

_TAG_RE = re.compile(r"<[^>]+>")


def _plain_snippet(snippet: str) -> str:
    return html.unescape(_TAG_RE.sub("", snippet or "")).strip()


class WikipediaSource(HTTPSource):
    """Searches Wikipedia articles for the channel's queries."""

    name = "wikipedia"

    def __init__(
        self,
        queries: list[str] | None = None,
        *,
        client=None,
        limit: int = 10,
        language: str = "en",
        timeout: float = 20.0,
    ) -> None:
        super().__init__(client=client, timeout=timeout)
        self.queries = list(queries or [])
        self.limit = limit
        self.language = language

    @property
    def api_url(self) -> str:
        return f"https://{self.language}.wikipedia.org/w/api.php"

    async def collect(self, channel: Channel) -> list[RawItem]:
        queries = self.queries or channel_queries(channel)
        items: list[RawItem] = []
        async with self.http() as client:
            for query in queries:
                response = await client.get(
                    self.api_url,
                    params={
                        "action": "query",
                        "list": "search",
                        "srsearch": query,
                        "format": "json",
                        "srlimit": self.limit,
                    },
                )
                response.raise_for_status()
                for hit in response.json().get("query", {}).get("search", []):
                    title = (hit.get("title") or "").strip()
                    if not title:
                        continue
                    page_id = hit.get("pageid")
                    url = (
                        f"https://{self.language}.wikipedia.org/?curid={page_id}"
                        if page_id
                        else f"https://{self.language}.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}"
                    )
                    items.append(
                        RawItem(
                            title=title,
                            url=url,
                            source=self.name,
                            summary=_plain_snippet(hit.get("snippet", ""))[:500],
                            query=query,
                        )
                    )
        return items
