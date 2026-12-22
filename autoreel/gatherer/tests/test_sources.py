"""Source parsing and HTTP behaviour with ``httpx.MockTransport`` (no network)."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from shared.db.models import Channel
from shared.providers.base import SearchResult
from shared.providers.mock import MockResearch

from app.sources.base import channel_queries
from app.sources.factory import build_default_sources
from app.sources.hackernews import HackerNewsSource
from app.sources.reddit import RedditSource
from app.sources.research import ResearchSearchSource
from app.sources.rss import RSSSource, parse_feed
from app.sources.trends import GoogleTrendsSource, MockTrendsProvider
from app.sources.wikipedia import WikipediaSource

RSS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Mystery news</title>
    <item>
      <title>First story</title>
      <link>https://news.example.com/first</link>
      <description>About mysteries</description>
      <pubDate>Mon, 01 Jun 2026 10:00:00 GMT</pubDate>
    </item>
    <item>
      <title>Second story</title>
      <link>https://news.example.com/second</link>
      <description>More mysteries</description>
    </item>
  </channel>
</rss>
"""

ATOM_XML = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Atom feed</title>
  <entry>
    <title>Atom story</title>
    <link href="https://atom.example.org/story"/>
    <summary>An atom summary</summary>
    <updated>2026-06-01T10:00:00Z</updated>
  </entry>
</feed>
"""


def channel() -> Channel:
    return Channel(
        name="Test Channel",
        niche="mysteries",
        audience="curious viewers",
        tone="calm",
        banned_topics=[],
        posting_schedule={},
    )


def test_parse_rss_items() -> None:
    items = parse_feed(RSS_XML)
    assert [item.title for item in items] == ["First story", "Second story"]
    assert items[0].url == "https://news.example.com/first"
    assert items[0].published_at is not None
    assert items[0].published_at.tzinfo is not None
    assert items[0].source == "rss"


def test_parse_atom_entries() -> None:
    items = parse_feed(ATOM_XML)
    assert len(items) == 1
    assert items[0].title == "Atom story"
    assert items[0].url == "https://atom.example.org/story"
    assert items[0].published_at is not None


def test_parse_invalid_xml_returns_empty() -> None:
    assert parse_feed("<rss><broken>") == []


def test_rss_source_fetches_configured_feed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://feeds.example.com/rss"
        return httpx.Response(200, text=RSS_XML)

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await RSSSource(["https://feeds.example.com/rss"], client=client).collect(channel())

    items = asyncio.run(scenario())
    assert len(items) == 2


def test_rss_http_error_propagates() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await RSSSource(["https://feeds.example.com/rss"], client=client).collect(channel())

    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(scenario())


def test_hacker_news_parses_algolia() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/search"
        assert request.url.params["query"] == "mysteries"
        assert request.url.params["tags"] == "story"
        return httpx.Response(
            200,
            json={
                "hits": [
                    {
                        "title": "A mystery story",
                        "url": "https://blog.example.com/mystery",
                        "story_text": "text",
                        "points": 120,
                        "created_at": "2026-06-01T09:00:00Z",
                        "objectID": "1",
                    },
                    {
                        "title": "Ask HN: mystery?",
                        "url": None,
                        "points": 3,
                        "created_at": "2026-05-31T09:00:00Z",
                        "objectID": "42",
                    },
                ]
            },
        )

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await HackerNewsSource(["mysteries"], client=client).collect(channel())

    items = asyncio.run(scenario())
    assert len(items) == 2
    assert items[0].engagement == 120
    assert items[0].published_at is not None
    assert items[1].url == "https://news.ycombinator.com/item?id=42"


def test_wikipedia_parses_search_results() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/w/api.php"
        assert request.url.params["srsearch"] == "lost colony"
        return httpx.Response(
            200,
            json={
                "query": {
                    "search": [
                        {
                            "title": "Roanoke Colony",
                            "pageid": 123,
                            "snippet": "The <b>lost</b> colony &amp; settlers",
                        }
                    ]
                }
            },
        )

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await WikipediaSource(["lost colony"], client=client).collect(channel())

    items = asyncio.run(scenario())
    assert len(items) == 1
    assert items[0].url == "https://en.wikipedia.org/?curid=123"
    assert "<b>" not in items[0].summary
    assert "&" in items[0].summary


def test_reddit_parses_public_json() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/r/mysteries/search.json"
        assert request.headers["user-agent"].startswith("AutoReel-Gatherer")
        return httpx.Response(
            200,
            json={
                "data": {
                    "children": [
                        {
                            "data": {
                                "title": "A Reddit mystery",
                                "permalink": "/r/mysteries/comments/x",
                                "selftext": "details",
                                "score": 77,
                                "created_utc": 1780000000.0,
                            }
                        }
                    ]
                }
            },
        )

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await RedditSource(["mysteries"], ["lost colony"], client=client).collect(channel())

    items = asyncio.run(scenario())
    assert len(items) == 1
    assert items[0].url == "https://www.reddit.com/r/mysteries/comments/x"
    assert items[0].engagement == 77
    assert items[0].published_at is not None


def test_trends_uses_pluggable_provider() -> None:
    provider = MockTrendsProvider(scores={"mystery": 82})
    items = asyncio.run(GoogleTrendsSource(provider, ["mystery"]).collect(channel()))
    assert len(items) == 1
    assert items[0].engagement == 82
    assert provider.calls == ["mystery"]
    assert items[0].url.startswith("https://trends.google.com/")


def test_trends_provider_can_decline() -> None:
    class NoData:
        name = "none"

        async def interest(self, keyword: str) -> float | None:
            return None

    assert asyncio.run(GoogleTrendsSource(NoData(), ["mystery"]).collect(channel())) == []


def test_research_search_source_adapts_shared_provider() -> None:
    provider = MockResearch(
        results=[
            SearchResult(
                title="YouTube result",
                url="https://youtube.example.com/watch?v=1",
                snippet="A video about mysteries",
            )
        ]
    )
    items = asyncio.run(ResearchSearchSource(provider, ["mysteries"], limit=2).collect(channel()))
    assert len(items) == 1
    assert items[0].source == "research:mock"
    assert items[0].query == "mysteries"


def test_channel_queries_default_to_niche() -> None:
    assert channel_queries(channel()) == ["mysteries"]
    configured = channel()
    configured.posting_schedule = {"queries": ["lost colony", "lighthouse"]}
    assert channel_queries(configured) == ["lost colony", "lighthouse"]


def test_default_factory_wires_configured_sources() -> None:
    configured = channel()
    configured.posting_schedule = {
        "rss": ["https://feeds.example.com/rss"],
        "subreddits": ["mysteries"],
        "queries": ["lost colony"],
        "format": "short",
    }
    sources = build_default_sources(configured)
    names = {source.name for source in sources}
    assert {"rss", "hacker_news", "wikipedia", "reddit", "google_trends", "research"} <= names
