"""BRIEF: assemble and validate the ``brief.json`` handoff contract."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from shared.db.models import Channel
from shared.schemas import Brief, KeyFact, VideoFormat

from app.angle import Angle
from app.config import GathererSettings, get_gatherer_settings
from app.text import tokenize


def channel_format(channel: Channel) -> VideoFormat:
    """The channel's configured format, defaulting to a short."""
    schedule = channel.posting_schedule or {}
    try:
        return VideoFormat(str(schedule.get("format", VideoFormat.SHORT)))
    except ValueError:
        return VideoFormat.SHORT


def _target_length(channel: Channel, video_format: VideoFormat, settings: GathererSettings) -> int:
    schedule = channel.posting_schedule or {}
    configured = schedule.get("target_length")
    if isinstance(configured, int) and configured > 0:
        return configured
    return (
        settings.short_target_length
        if video_format is VideoFormat.SHORT
        else settings.long_target_length
    )


def _hashtags(channel: Channel, topic: str, video_format: VideoFormat) -> list[str]:
    tags: list[str] = []
    for token in tokenize(f"{channel.niche} {topic}"):
        if len(token) > 24:  # keep platform-valid hashtags
            continue
        tag = f"#{token}"
        if tag not in tags:
            tags.append(tag)
    suffix = "#shorts" if video_format is VideoFormat.SHORT else "#documentary"
    if suffix not in tags:
        tags.append(suffix)
    return tags[:8]


def _keywords(channel: Channel, topic: str) -> list[str]:
    keywords: list[str] = []
    for token in tokenize(f"{topic} {channel.niche}"):
        if token not in keywords:
            keywords.append(token)
    return keywords[:10]


def _visual_suggestions(topic: str, facts: list[KeyFact]) -> list[str]:
    suggestions = [
        f"Archival-style imagery related to {topic}",
        "Map or diagram illustrating the main claim",
        "Close-up of primary-source documents or headlines",
    ]
    if any(fact.confidence.value == "unconfirmed" for fact in facts):
        suggestions.append("Split-screen 'confirmed vs alleged' comparison card")
    return suggestions


def build_brief(
    *,
    channel: Channel,
    topic: str,
    trend_score: float,
    key_facts: list[KeyFact],
    angle: Angle,
    risk_notes: list[str] | None = None,
    now: datetime | None = None,
    brief_id: UUID | None = None,
    settings: GathererSettings | None = None,
) -> Brief:
    """Construct the strict Brief contract (validating it on the way out)."""
    settings = settings or get_gatherer_settings()
    now = now or datetime.now(timezone.utc)
    video_format = channel_format(channel)
    deadline_hours = (
        settings.brief_deadline_hours
        if video_format is VideoFormat.SHORT
        else settings.brief_deadline_hours_long
    )
    brief = Brief(
        brief_id=brief_id or uuid4(),
        channel_id=channel.id,
        format=video_format,
        topic=topic,
        angle=angle.angle,
        hook=angle.hook,
        key_facts=key_facts,
        tone=(channel.tone or "engaging")[:200],
        target_length=_target_length(channel, video_format, settings),
        visual_suggestions=_visual_suggestions(topic, key_facts),
        keywords=_keywords(channel, topic),
        hashtags=_hashtags(channel, topic, video_format),
        risk_notes=list(risk_notes or []),
        trend_score=round(max(0.0, min(100.0, trend_score)), 2),
        deadline=now + timedelta(hours=deadline_hours),
    )
    # Round-trip through JSON so consumers see exactly what storage will hold.
    return Brief.model_validate(brief.model_dump(mode="json"))
