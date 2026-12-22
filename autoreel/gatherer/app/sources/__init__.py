"""Research sources for the Gatherer."""

from app.sources.base import RawItem, Source
from app.sources.factory import build_default_sources
from app.sources.hackernews import HackerNewsSource
from app.sources.mock import MockSource
from app.sources.reddit import RedditSource
from app.sources.research import ResearchSearchSource
from app.sources.rss import RSSSource, parse_feed
from app.sources.trends import GoogleTrendsSource, MockTrendsProvider, TrendsProvider
from app.sources.wikipedia import WikipediaSource

__all__ = [
    "GoogleTrendsSource",
    "HackerNewsSource",
    "MockSource",
    "MockTrendsProvider",
    "RSSSource",
    "RawItem",
    "RedditSource",
    "ResearchSearchSource",
    "Source",
    "TrendsProvider",
    "WikipediaSource",
    "build_default_sources",
    "parse_feed",
]
