"""SCRIPT stage: brief -> structured scene plan.

The LLM is asked for strict JSON. Real models routinely return fenced blocks,
trailing commas or a missing field, so the parser repairs what it can, coerces
the payload into :class:`ScriptPlan`, and finally falls back to a deterministic
template built from the brief. Duration and format constraints are always
re-applied locally, never trusted from the model.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from shared.providers.base import LLMProvider
from shared.schemas import Brief
from shared.schemas.common import ClaimConfidence, VideoFormat

from app.channel import ChannelSettings
from app.pipeline.async_utils import run_async
from app.pipeline.models import Chapter, Scene, ScriptPlan

logger = logging.getLogger("creator.pipeline.script")

SHORT_MIN_SECONDS = 30.0
SHORT_MAX_SECONDS = 60.0
LONG_MIN_SECONDS = 300.0
LONG_MAX_SECONDS = 720.0

SHORT_ASPECT = "9:16"
LONG_ASPECT = "16:9"

_FENCE_START = re.compile(r"^```[a-zA-Z0-9_-]*\s*")
_FENCE_END = re.compile(r"\s*```$")
_TRAILING_COMMA = re.compile(r",\s*([}\]])")

SYSTEM_PROMPT = (
    "You are a professional short-form and long-form video scriptwriter. "
    "You answer with strict JSON only -- no prose, no markdown fences."
)


def aspect_ratio_for(video_format: VideoFormat) -> str:
    return SHORT_ASPECT if video_format is VideoFormat.SHORT else LONG_ASPECT


def clamp_target_length(target: int | float, video_format: VideoFormat) -> float:
    """Clamp the brief's target duration into the product range."""
    if video_format is VideoFormat.SHORT:
        return float(min(SHORT_MAX_SECONDS, max(SHORT_MIN_SECONDS, target)))
    return float(min(LONG_MAX_SECONDS, max(LONG_MIN_SECONDS, target)))


def build_script_prompt(brief: Brief, channel: ChannelSettings, video_format: VideoFormat) -> str:
    """Prompt asking for structured JSON scenes."""
    target = clamp_target_length(brief.target_length, video_format)
    facts = "\n".join(
        f"- {fact.claim} (confidence: {fact.confidence.value})" for fact in brief.key_facts
    )
    visuals = "; ".join(brief.visual_suggestions) or "none provided"
    if video_format is VideoFormat.SHORT:
        rules = (
            "Vertical short video (9:16), 30-60 seconds total. The hook must land "
            "within the first 3 seconds. 4-7 fast scenes, one idea per scene, and a "
            "short call to action at the end."
        )
    else:
        rules = (
            "Horizontal long-form video (16:9), 5-12 minutes total, at least 8 scenes. "
            "Every scene must carry a 'chapter' title so the viewer can navigate. "
            "Open with an intro, develop the facts, then recap."
        )
    return f"""Write a video script for the channel "{channel.name}" (niche: {channel.niche}).
Tone: {channel.tone}. Language: {channel.language}. Target duration: {target:.0f} seconds.
Format rules: {rules}

Topic: {brief.topic}
Angle: {brief.angle}
Required opening hook: {brief.hook}
Audience: {brief.trend_score}/100 trend score -- keep it timely but never invent facts.

Facts you may use (do not add claims beyond these):
{facts}

Visual suggestions: {visuals}
Keywords: {", ".join(brief.keywords) or "none"}

Return STRICT JSON with this exact shape:
{{
  "scenes": [
    {{
      "narration": "spoken words for the scene",
      "visual_prompt": "what the camera shows",
      "duration_seconds": 8.0,
      "chapter": "chapter title (long-form only)"
    }}
  ],
  "chapters": [{{"title": "Chapter title", "start_seconds": 0.0}}]
}}
"""


def _brace_slice(text: str) -> str | None:
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        return None
    return text[start : end + 1]


def _loads(candidate: str) -> dict[str, Any] | None:
    try:
        data = json.loads(candidate)
    except (json.JSONDecodeError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def parse_json_object(text: str) -> tuple[dict[str, Any] | None, bool]:
    """Extract a JSON object from model output.

    Returns:
        ``(payload, repaired)`` -- ``repaired`` is True when the payload needed
        fence stripping, substring extraction, quote normalization or trailing
        comma removal.
    """
    if not text:
        return None, False
    cleaned = _FENCE_END.sub("", _FENCE_START.sub("", text.strip())).strip()

    direct = _loads(cleaned)
    if direct is not None:
        return direct, False

    sliced = _brace_slice(cleaned)
    if sliced is not None:
        direct = _loads(sliced)
        if direct is not None:
            return direct, True
        cleaned = sliced

    normalized = (
        cleaned.replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2018", "'")
        .replace("\u2019", "'")
    )
    normalized = _TRAILING_COMMA.sub(r"\1", normalized)
    repaired = _loads(normalized)
    if repaired is not None:
        return repaired, True
    return None, False


def _coerce_payload(
    payload: dict[str, Any], brief: Brief, video_format: VideoFormat
) -> tuple[ScriptPlan | None, bool]:
    """Best-effort structural repair of an LLM payload."""
    scenes_raw = payload.get("scenes") or payload.get("script") or payload.get("segments")
    if isinstance(scenes_raw, dict):
        scenes_raw = scenes_raw.get("scenes")
    if not isinstance(scenes_raw, list):
        return None, False

    repaired = False
    scenes: list[Scene] = []
    for raw in scenes_raw:
        if not isinstance(raw, dict):
            repaired = True
            continue
        narration = (
            raw.get("narration")
            or raw.get("text")
            or raw.get("voiceover")
            or raw.get("line")
            or raw.get("script")
        )
        if not isinstance(narration, str) or not narration.strip():
            repaired = True
            continue
        visual = (
            raw.get("visual_prompt")
            or raw.get("visual")
            or raw.get("image_prompt")
            or raw.get("shot")
        )
        if not visual:
            visual = f"Cinematic b-roll illustrating: {narration.strip()[:120]}"
            repaired = True
        duration_raw = raw.get("duration_seconds", raw.get("duration", raw.get("seconds")))
        try:
            duration = float(duration_raw)
        except (TypeError, ValueError):
            duration = 0.0
            repaired = True
        if duration <= 0:
            duration = 5.0
            repaired = True
        chapter = raw.get("chapter") or raw.get("chapter_title")
        scenes.append(
            Scene(
                index=len(scenes),
                narration=narration.strip(),
                visual_prompt=str(visual).strip(),
                duration_seconds=duration,
                chapter=str(chapter).strip() if chapter else None,
            )
        )

    if not scenes:
        return None, repaired

    chapters: list[Chapter] = []
    chapters_raw = payload.get("chapters")
    if isinstance(chapters_raw, list):
        for item in chapters_raw:
            if not isinstance(item, dict) or not item.get("title"):
                continue
            try:
                start = float(item.get("start_seconds", item.get("start", 0.0)))
            except (TypeError, ValueError):
                start = 0.0
            chapters.append(Chapter(title=str(item["title"]).strip(), start_seconds=max(0.0, start)))

    plan = ScriptPlan(
        format=video_format,
        aspect_ratio=aspect_ratio_for(video_format),
        hook=brief.hook,
        scenes=scenes,
        chapters=chapters,
        total_duration=sum(scene.duration_seconds for scene in scenes),
        source="llm",
    )
    return plan, repaired


def _fact_sentence(fact: Any) -> str:
    claim = fact.claim.strip()
    if fact.confidence is ClaimConfidence.CONFIRMED:
        sentence = claim
    else:
        sentence = f"It is reported that {claim[0].lower() + claim[1:]}"
    if not sentence.endswith((".", "!", "?")):
        sentence += "."
    return sentence


def _visual_for(brief: Brief, index: int, fallback: str) -> str:
    if brief.visual_suggestions:
        return brief.visual_suggestions[index % len(brief.visual_suggestions)]
    return f"Cinematic b-roll illustrating: {fallback[:140]}"


def _shorten(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "\u2026"


def template_script(brief: Brief, channel: ChannelSettings, video_format: VideoFormat) -> ScriptPlan:
    """Deterministic fallback used when the LLM output cannot be repaired."""
    facts = list(brief.key_facts[:6])
    scenes: list[Scene] = []

    if video_format is VideoFormat.SHORT:
        narrations = [brief.hook, *(_fact_sentence(fact) for fact in facts)]
        narrations.append(f"Follow for more on {brief.topic}.")
        for index, narration in enumerate(narrations):
            scenes.append(
                Scene(
                    index=index,
                    narration=narration,
                    visual_prompt=_visual_for(brief, index, narration),
                    duration_seconds=1.0,
                )
            )
        chapters: list[Chapter] = []
    else:
        chapter_titles = ["Introduction"]
        for fact in facts[:3]:
            chapter_titles.append(_shorten(fact.claim, 50))
        chapter_titles.append("Closing")

        scenes.append(
            Scene(
                index=0,
                narration=f"Welcome. {brief.hook}",
                visual_prompt=_visual_for(brief, 0, brief.hook),
                duration_seconds=2.0,
                chapter=chapter_titles[0],
            )
        )
        scenes.append(
            Scene(
                index=1,
                narration=f"In this video: {brief.angle}",
                visual_prompt=_visual_for(brief, 1, brief.angle),
                duration_seconds=2.0,
                chapter=chapter_titles[0],
            )
        )
        for offset, fact in enumerate(facts):
            chapter = chapter_titles[min(1 + offset, len(chapter_titles) - 2)]
            scenes.append(
                Scene(
                    index=len(scenes),
                    narration=_fact_sentence(fact),
                    visual_prompt=_visual_for(brief, len(scenes), fact.claim),
                    duration_seconds=2.0,
                    chapter=chapter,
                )
            )
        scenes.append(
            Scene(
                index=len(scenes),
                narration=f"Why it matters: {brief.topic} is part of a larger story worth following.",
                visual_prompt=_visual_for(brief, len(scenes), brief.topic),
                duration_seconds=2.0,
                chapter=chapter_titles[-1],
            )
        )
        scenes.append(
            Scene(
                index=len(scenes),
                narration=f"Thanks for watching. Keep asking questions about {brief.topic}.",
                visual_prompt=_visual_for(brief, len(scenes), brief.topic),
                duration_seconds=2.0,
                chapter=chapter_titles[-1],
            )
        )
        chapters = []

    return ScriptPlan(
        format=video_format,
        aspect_ratio=aspect_ratio_for(video_format),
        hook=brief.hook,
        scenes=scenes,
        chapters=chapters,
        total_duration=sum(scene.duration_seconds for scene in scenes),
        source="template",
    )


def _water_fill(weights: list[float], target: float, min_each: float) -> list[float]:
    """Split ``target`` proportionally while giving every scene ``min_each``."""
    count = len(weights)
    if count == 0:
        return []
    if count * min_each >= target:
        return [round(target / count, 2)] * count
    free = target - min_each * count
    total_weight = sum(weights) or float(count)
    durations = [min_each + (weight / total_weight) * free for weight in weights]
    rounded = [round(duration, 2) for duration in durations]
    rounded[-1] = round(target - sum(rounded[:-1]), 2)
    return rounded


def distribute_durations(
    weights: list[float],
    target: float,
    video_format: VideoFormat,
) -> list[float]:
    """Scale scene durations to exactly ``target`` seconds.

    Shorts reserve at most 3 seconds for the hook scene so the hook lands inside
    the first 3 seconds; every scene keeps a sensible minimum length.
    """
    if not weights:
        return []
    min_each = 2.0 if video_format is VideoFormat.SHORT else 8.0
    min_each = min(min_each, target / len(weights))
    safe_weights = [max(0.1, weight) for weight in weights]

    if video_format is VideoFormat.SHORT and len(weights) > 1:
        first = min(3.0, max(1.0, target - min_each * (len(weights) - 1)))
        rest = _water_fill(safe_weights[1:], target - first, min_each)
        return [round(first, 2), *rest]
    return _water_fill(safe_weights, target, min_each)


def _build_chapters(
    scenes: list[Scene], raw_chapters: list[Chapter], video_format: VideoFormat
) -> list[Chapter]:
    if video_format is VideoFormat.SHORT:
        return []

    starts: list[float] = []
    elapsed = 0.0
    for scene in scenes:
        starts.append(round(elapsed, 2))
        elapsed += scene.duration_seconds
    total = elapsed

    chapters: list[Chapter] = []
    seen_titles: set[str] = set()
    for scene, start in zip(scenes, starts):
        title = (scene.chapter or "").strip()
        if not title or title.lower() in seen_titles:
            continue
        seen_titles.add(title.lower())
        chapters.append(Chapter(title=title, start_seconds=start))

    if not chapters and raw_chapters:
        for chapter in sorted(raw_chapters, key=lambda item: item.start_seconds):
            if chapter.start_seconds >= total:
                continue
            chapters.append(chapter)

    if not chapters or len(chapters) < 2:
        titles = ["Opening", "The story", "What it means", "Closing"]
        count = min(4, max(2, len(scenes) // 2 or 2))
        chapters = []
        for index in range(count):
            scene_index = min(len(scenes) - 1, round(index * (len(scenes) - 1) / max(1, count - 1)))
            chapters.append(
                Chapter(
                    title=titles[min(index, len(titles) - 1)],
                    start_seconds=starts[scene_index],
                )
            )

    deduped: dict[float, Chapter] = {}
    for chapter in chapters:
        deduped.setdefault(chapter.start_seconds, chapter)
    ordered = [deduped[start] for start in sorted(deduped)]
    if ordered and ordered[0].start_seconds > 0:
        ordered.insert(0, Chapter(title="Opening", start_seconds=0.0))
    return ordered


def normalize_plan(plan: ScriptPlan, brief: Brief, video_format: VideoFormat) -> ScriptPlan:
    """Enforce format, hook placement, duration and chapter rules."""
    target = clamp_target_length(brief.target_length, video_format)
    scenes = [scene.model_copy(update={"index": index}) for index, scene in enumerate(plan.scenes)]

    if video_format is VideoFormat.SHORT and scenes:
        first = scenes[0]
        if brief.hook.lower() not in first.narration.lower():
            scenes[0] = first.model_copy(update={"narration": f"{brief.hook} {first.narration}"})

    durations = distribute_durations(
        [scene.duration_seconds for scene in scenes], target, video_format
    )
    scenes = [
        scene.model_copy(update={"duration_seconds": duration})
        for scene, duration in zip(scenes, durations)
    ]
    chapters = _build_chapters(scenes, plan.chapters, video_format)

    return ScriptPlan(
        format=video_format,
        aspect_ratio=aspect_ratio_for(video_format),
        hook=brief.hook,
        scenes=scenes,
        chapters=chapters,
        total_duration=round(sum(durations), 2),
        source=plan.source,
    )


def generate_script(
    brief: Brief,
    channel: ChannelSettings,
    llm: LLMProvider,
    video_format: VideoFormat | None = None,
) -> ScriptPlan:
    """Ask the LLM for a script, repair it, or fall back to the template."""
    video_format = video_format or brief.format
    prompt = build_script_prompt(brief, channel, video_format)
    result = run_async(
        llm.generate(prompt, system=SYSTEM_PROMPT, max_tokens=2500, temperature=0.7)
    )
    payload, parse_repaired = parse_json_object(result.text or "")

    plan: ScriptPlan | None = None
    coerce_repaired = False
    if payload is not None:
        plan, coerce_repaired = _coerce_payload(payload, brief, video_format)

    if plan is None:
        logger.warning(
            "script_llm_output_invalid",
            extra={"job_format": video_format.value, "fallback": "template"},
        )
        plan = template_script(brief, channel, video_format)
    elif parse_repaired or coerce_repaired:
        plan = plan.model_copy(update={"source": "llm-repaired"})

    return normalize_plan(plan, brief, video_format)
