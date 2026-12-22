"""Everything a check may need, passed as one immutable-ish dataclass.

Checks are plain functions ``CheckContext -> TestCheck``; they never reach for
globals, so a check can be unit-tested with hand-built contexts and new inputs
can be added here without changing every signature.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.config import TesterSettings
from shared.db.models import Channel, Job
from shared.providers.base import LLMProvider
from shared.schemas import Brief, Manifest
from shared.storage import HandoffStorage


def utcnow() -> datetime:
    """Timezone-aware UTC clock (tests inject their own ``now``)."""
    return datetime.now(timezone.utc)


@dataclass
class CheckContext:
    """Inputs shared by every check of one test run."""

    job_id: UUID
    manifest: Manifest
    script: dict[str, Any]
    storage: HandoffStorage
    now: datetime = field(default_factory=utcnow)
    brief: Brief | None = None
    job: Job | None = None
    channel: Channel | None = None
    settings: TesterSettings = field(default_factory=TesterSettings)
    db: Session | None = None
    #: Optional independent LLM used by checks that can ask for a second
    #: opinion. Checks must degrade gracefully when it is None.
    llm: LLMProvider | None = None
    video_key: str | None = None
    thumbnail_key: str | None = None

    def narration(self) -> str:
        """The spoken script text, when the Creator provided it."""
        value = self.script.get("narration") or self.script.get("script") or ""
        return value if isinstance(value, str) else ""

    def content_text(self) -> str:
        """Title, description, hashtags, narration and script text joined."""
        parts: list[str] = [
            self.manifest.title,
            self.manifest.description,
            " ".join(self.manifest.hashtags),
            self.narration(),
        ]
        extra = self.script.get("text")
        if isinstance(extra, str):
            parts.append(extra)
        return "\n".join(part for part in parts if part)

    def sources(self) -> list[str]:
        """Source URLs the script or brief declares."""
        found: list[str] = []
        raw = self.script.get("sources")
        if isinstance(raw, list):
            found.extend(str(item) for item in raw if item)
        if self.brief is not None:
            for fact in self.brief.key_facts:
                found.extend(str(url) for url in fact.sources)
        return found
