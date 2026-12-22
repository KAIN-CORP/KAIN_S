"""THUMBNAIL + METADATA stage: titles, description, hashtags, thumbnail."""

from __future__ import annotations

import logging
from pathlib import Path

from shared.providers.base import ImageProvider
from shared.schemas import Brief
from shared.schemas.common import VideoFormat

from app.channel import ChannelSettings
from app.pipeline.async_utils import run_async
from app.pipeline.models import ScriptPlan, VideoMetadata

logger = logging.getLogger("creator.pipeline.metadata")

MAX_TITLE = 100
MAX_DESCRIPTION = 5000
MAX_HASHTAGS = 12


def _truncate(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "\u2026"


def _normalize_hashtag(tag: str) -> str:
    cleaned = "".join(char for char in tag if char.isalnum() or char in "_-")
    return f"#{cleaned}" if cleaned else ""


def _hashtags(brief: Brief, channel: ChannelSettings) -> list[str]:
    raw = [*brief.hashtags, *brief.keywords, channel.niche, *brief.topic.split()[:3]]
    seen: set[str] = set()
    result: list[str] = []
    for item in raw:
        tag = _normalize_hashtag(item)
        if not tag or tag.lower() in seen:
            continue
        seen.add(tag.lower())
        result.append(tag)
        if len(result) >= MAX_HASHTAGS:
            break
    return result or ["#shorts"]


def _title_variants(brief: Brief) -> list[str]:
    topic = _truncate(brief.topic, 70)
    candidates = [
        brief.hook,
        f"{topic}: what you need to know",
        f"{topic} explained",
        f"The truth about {topic}",
    ]
    variants: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        title = _truncate(candidate, MAX_TITLE)
        if not title or title.lower() in seen:
            continue
        seen.add(title.lower())
        variants.append(title)
    return variants


def _description(brief: Brief, hashtags: list[str]) -> str:
    lines = [brief.hook, "", brief.angle, "", "In this video:"]
    lines += [f"- {fact.claim}" for fact in brief.key_facts]
    if brief.keywords:
        lines += ["", "Topics: " + ", ".join(brief.keywords)]
    lines += ["", " ".join(hashtags), "", "AI-assisted production."]
    return _truncate("\n".join(lines), MAX_DESCRIPTION)


def _thumbnail_prompt(brief: Brief, channel: ChannelSettings, video_format: VideoFormat) -> str:
    orientation = "vertical 9:16" if video_format is VideoFormat.SHORT else "horizontal 16:9"
    visual = brief.visual_suggestions[0] if brief.visual_suggestions else brief.topic
    return (
        f"Eye-catching {orientation} video thumbnail for '{brief.topic}'. "
        f"Visual: {visual}. Hook text: '{brief.hook}'. "
        f"Brand color {channel.primary_color}, font {channel.font_family}. "
        "High contrast, readable at small sizes, no watermarks."
    )


def generate_metadata(
    brief: Brief,
    script: ScriptPlan,
    channel: ChannelSettings,
    image_provider: ImageProvider,
    out_dir: Path,
) -> VideoMetadata:
    """Build publish metadata and render the thumbnail."""
    out_dir.mkdir(parents=True, exist_ok=True)
    hashtags = _hashtags(brief, channel)
    variants = _title_variants(brief)
    title = variants[0] if variants else _truncate(brief.topic, MAX_TITLE)
    prompt = _thumbnail_prompt(brief, channel, script.format)

    size = "1080x1920" if script.format is VideoFormat.SHORT else "1280x720"
    thumbnail_path = out_dir / "thumbnail.jpg"
    asset = run_async(
        image_provider.generate_image(prompt, size=size, out_path=str(thumbnail_path))
    )
    logger.info(
        "thumbnail_generated",
        extra={"provider": getattr(image_provider, "name", "unknown"), "size": size},
    )

    return VideoMetadata(
        title=title,
        title_variants=variants,
        description=_description(brief, hashtags),
        hashtags=hashtags,
        thumbnail_prompt=prompt,
        thumbnail_path=asset.path,
        thumbnail_provider=getattr(image_provider, "name", "unknown"),
        thumbnail_license=asset.license,
    )
