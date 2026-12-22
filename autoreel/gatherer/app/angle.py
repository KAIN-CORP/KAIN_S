"""ANGLE: pick a hook and an angle, with an LLM when available.

The LLM is optional: with no provider (or a failed/invalid response) a
deterministic template keeps the pipeline running offline and in tests.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

from shared.db.models import Channel
from shared.providers.base import LLMProvider
from shared.schemas import ClaimConfidence, KeyFact

logger = logging.getLogger(__name__)

_HOOK_TEMPLATES = (
    "What if everything you know about {topic} is backwards?",
    "The real story behind {topic} is stranger than the headline.",
    "{topic}: the detail almost everyone misses.",
    "We checked {topic} against independent sources. Here is what held up.",
)


@dataclass(frozen=True, slots=True)
class Angle:
    """The creative framing handed to the Creator."""

    hook: str
    angle: str


def _clip(value: str, limit: int) -> str:
    return value.strip()[:limit]


def template_angle(
    topic: str,
    channel: Channel,
    facts: list[KeyFact],
    instruction: str | None = None,
) -> Angle:
    """Deterministic fallback that uses only confirmed facts in its promise."""
    index = sum(ord(char) for char in topic) % len(_HOOK_TEMPLATES)
    hook = _clip(_HOOK_TEMPLATES[index].format(topic=topic), 500)
    confirmed = sum(1 for fact in facts if fact.confidence is ClaimConfidence.CONFIRMED)
    audience = channel.audience or "a general audience"
    tone = channel.tone or "clear and engaging"
    angle = (
        f"Explain {topic} to {audience} in a {tone} tone, separating "
        f"{confirmed} independently confirmed claim(s) from open questions and clearly "
        "labeling speculation as theory."
    )
    if instruction:
        angle += f" Owner instruction for today: {instruction}"
    return Angle(hook=hook, angle=_clip(angle, 2000))


def _extract_json(text: str) -> dict:
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("no JSON object in LLM response")
    payload = json.loads(text[start : end + 1])
    if not isinstance(payload, dict):
        raise ValueError("LLM response is not a JSON object")
    return payload


async def generate_angle(
    topic: str,
    channel: Channel,
    facts: list[KeyFact],
    *,
    llm: LLMProvider | None = None,
    instruction: str | None = None,
) -> Angle:
    """Ask the LLM for ``{hook, angle}`` JSON, falling back to a template."""
    if llm is not None:
        prompt = (
            "You are the research desk of a video channel. Reply with JSON only: "
            '{"hook": "...", "angle": "..."}.\n'
            f"Channel niche: {channel.niche}\nAudience: {channel.audience}\nTone: {channel.tone}\n"
            f"Topic: {topic}\n"
            "Key facts:\n"
            + "\n".join(f"- [{fact.confidence.value}] {fact.claim}" for fact in facts)
            + "\nThe hook must be <= 500 chars and the angle <= 2000 chars. "
            "Never invent facts beyond the list; label speculation as theory."
        )
        if instruction:
            prompt += f"\nOwner instruction for today (follow it without inventing facts): {instruction}"
        try:
            result = await llm.generate(
                prompt,
                system="You write concise, honest video research angles.",
                max_tokens=400,
                temperature=0.7,
            )
            payload = _extract_json(result.text)
            hook = _clip(str(payload.get("hook", "")), 500)
            angle = _clip(str(payload.get("angle", "")), 2000)
            if hook and angle:
                return Angle(hook=hook, angle=angle)
            logger.warning("angle.llm_incomplete", extra={"topic": topic})
        except Exception as exc:  # provider errors must never kill the brief
            logger.warning("angle.llm_failed", extra={"topic": topic, "error": str(exc)})
    return template_angle(topic, channel, facts, instruction=instruction)
