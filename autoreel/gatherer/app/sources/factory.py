"""Assemble the default source list for a channel."""

from __future__ import annotations

from shared.db.models import Channel
from shared.providers.base import ProviderCapability, ResearchProvider
from shared.providers.registry import build_provider

from app.config import GathererSettings, get_gatherer_settings
from app.sources.base import Source, channel_queries, channel_schedule, nested_sources
from app.sources.hackernews import HackerNewsSource
from app.sources.reddit import RedditSource
from app.sources.research import ResearchSearchSource
from app.sources.rss import RSSSource
from app.sources.trends import GoogleTrendsSource, MockTrendsProvider, TrendsProvider
from app.sources.wikipedia import WikipediaSource


def build_default_sources(
    channel: Channel,
    *,
    settings: GathererSettings | None = None,
    research_provider: ResearchProvider | None = None,
    trends_provider: TrendsProvider | None = None,
    client=None,
) -> list[Source]:
    """Wire every source that makes sense for ``channel``.

    RSS feeds, subreddits and extra queries come from
    ``channel.posting_schedule`` (``rss``, ``subreddits``, ``queries`` or the
    nested ``sources`` object). A caller can inject providers/clients -- tests
    do exactly that so nothing touches the network.
    """
    settings = settings or get_gatherer_settings()
    schedule = channel_schedule(channel)
    queries = channel_queries(channel)
    sources: list[Source] = []

    rss_urls = schedule.get("rss") or nested_sources(channel).get("rss") or []
    if rss_urls:
        sources.append(
            RSSSource(
                [str(url) for url in rss_urls],
                client=client,
                limit=settings.max_items_per_source,
                timeout=settings.source_timeout_seconds,
            )
        )

    sources.append(
        HackerNewsSource(
            queries,
            client=client,
            limit=settings.max_items_per_source,
            timeout=settings.source_timeout_seconds,
        )
    )
    sources.append(
        WikipediaSource(
            queries,
            client=client,
            limit=settings.max_items_per_source,
            timeout=settings.source_timeout_seconds,
        )
    )

    subreddits = schedule.get("subreddits") or nested_sources(channel).get("subreddits") or []
    if subreddits:
        sources.append(
            RedditSource(
                [str(sub) for sub in subreddits],
                queries,
                client=client,
                limit=settings.max_items_per_source,
                timeout=settings.source_timeout_seconds,
            )
        )

    sources.append(GoogleTrendsSource(trends_provider or MockTrendsProvider(), queries))

    research = research_provider or build_provider("mock", ProviderCapability.RESEARCH)
    sources.append(ResearchSearchSource(research, queries, limit=settings.max_items_per_source))
    return sources
