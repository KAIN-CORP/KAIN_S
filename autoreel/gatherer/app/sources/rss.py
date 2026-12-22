"""RSS 2.0 / Atom feeds parsed with the standard library's ElementTree."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime

from shared.db.models import Channel

from app.sources.base import HTTPSource, RawItem, channel_schedule, ensure_utc, nested_sources


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _child_text(element: ET.Element, *names: str) -> str:
    for child in element:
        if _local_name(child.tag) in names and child.text and child.text.strip():
            return child.text.strip()
    return ""


def _child_link(element: ET.Element) -> str:
    for child in element:
        if _local_name(child.tag) != "link":
            continue
        if child.text and child.text.strip():
            return child.text.strip()
        href = child.get("href")
        if href:
            return href.strip()
    return ""


def _parse_date(value: str) -> datetime | None:
    if not value:
        return None
    try:
        return ensure_utc(parsedate_to_datetime(value))
    except (TypeError, ValueError):
        pass
    try:
        return ensure_utc(datetime.fromisoformat(value.replace("Z", "+00:00")))
    except ValueError:
        return None


def parse_feed(xml_text: str, *, source_name: str = "rss", limit: int = 20) -> list[RawItem]:
    """Parse RSS ``<item>`` or Atom ``<entry>`` elements into raw items."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []

    items: list[RawItem] = []
    seen: set[str] = set()

    def add(title: str, url: str, summary: str, published: str) -> None:
        if not title or not url or url in seen or len(items) >= limit:
            return
        seen.add(url)
        items.append(
            RawItem(
                title=title,
                url=url,
                source=source_name,
                summary=summary[:500],
                published_at=_parse_date(published),
            )
        )

    for element in root.iter():
        tag = _local_name(element.tag)
        if tag not in {"item", "entry"}:
            continue
        title = _child_text(element, "title")
        url = _child_link(element)
        summary = _child_text(element, "description", "summary", "content")
        published = _child_text(element, "pubdate", "published", "updated", "date")
        add(title, url, summary, published)
        if len(items) >= limit:
            break
    return items


class RSSSource(HTTPSource):
    """Collects the channel's configured RSS/news feeds."""

    name = "rss"

    def __init__(
        self,
        feed_urls: list[str] | None = None,
        *,
        client=None,
        limit: int = 20,
        timeout: float = 20.0,
    ) -> None:
        super().__init__(client=client, timeout=timeout)
        self.feed_urls = list(feed_urls or [])
        self.limit = limit

    def _urls(self, channel: Channel) -> list[str]:
        if self.feed_urls:
            return self.feed_urls
        schedule = channel_schedule(channel)
        configured = schedule.get("rss") or nested_sources(channel).get("rss") or []
        return [str(url).strip() for url in configured if str(url).strip()]

    async def collect(self, channel: Channel) -> list[RawItem]:
        urls = self._urls(channel)
        if not urls:
            return []
        collected: list[RawItem] = []
        async with self.http() as client:
            for url in urls:
                response = await client.get(url)
                response.raise_for_status()
                collected.extend(parse_feed(response.text, source_name=self.name, limit=self.limit))
        return collected
