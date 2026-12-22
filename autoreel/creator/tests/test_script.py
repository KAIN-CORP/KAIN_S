"""SCRIPT stage: LLM JSON parsing, repair and deterministic fallback."""

from __future__ import annotations

import json

from shared.db.models import Channel
from shared.providers.mock import MockLLM
from shared.schemas.common import VideoFormat

from app.channel import channel_settings
from app.pipeline.script import (
    LONG_ASPECT,
    SHORT_ASPECT,
    generate_script,
    normalize_plan,
    parse_json_object,
    template_script,
)

VALID_JSON = json.dumps(
    {
        "scenes": [
            {
                "narration": "A colony disappears without a trace.",
                "visual_prompt": "An empty fort at dusk",
                "duration_seconds": 6,
            },
            {
                "narration": "Only one word remains: CROATOAN.",
                "visual_prompt": "A carved wooden post",
                "duration_seconds": 10,
            },
            {
                "narration": "Follow for the full investigation.",
                "visual_prompt": "A map with pins",
                "duration_seconds": 4,
            },
        ]
    }
)

BROKEN_JSON = (
    "```json\n"
    '{"scenes": [{"narration": "The hook lands fast.", "duration_seconds": 5,},]}\n'
    "```"
)


def test_valid_llm_json_is_parsed_and_normalized(brief, channel: Channel) -> None:
    plan = generate_script(
        brief, channel_settings(channel), MockLLM(responses=[VALID_JSON]), VideoFormat.SHORT
    )

    assert plan.source == "llm"
    assert plan.aspect_ratio == SHORT_ASPECT
    assert len(plan.scenes) == 3
    assert 30 <= plan.total_duration <= 60
    assert abs(plan.total_duration - brief.target_length) < 0.01
    # Hook must land inside the first 3 seconds.
    assert plan.scenes[0].duration_seconds <= 3.0
    assert brief.hook.lower() in plan.scenes[0].narration.lower()
    assert plan.chapters == []


def test_broken_json_is_repaired(brief, channel: Channel) -> None:
    plan = generate_script(
        brief, channel_settings(channel), MockLLM(responses=[BROKEN_JSON]), VideoFormat.SHORT
    )

    assert plan.source == "llm-repaired"
    assert "The hook lands fast." in plan.scenes[0].narration
    assert plan.scenes[0].visual_prompt  # repaired from the narration
    assert abs(plan.total_duration - brief.target_length) < 0.01


def test_unparseable_llm_output_falls_back_to_template(brief, channel: Channel) -> None:
    plan = generate_script(
        brief,
        channel_settings(channel),
        MockLLM(responses=["I am unable to write that script."]),
        VideoFormat.SHORT,
    )

    assert plan.source == "template"
    assert len(plan.scenes) >= 3
    assert 30 <= plan.total_duration <= 60
    assert plan.aspect_ratio == SHORT_ASPECT
    assert plan.scenes[0].narration.lower().startswith(brief.hook.lower()[:20])


def test_template_long_format_has_chapters_and_multiple_scenes(
    brief_factory, channel: Channel
) -> None:
    long_brief = brief_factory(video_format=VideoFormat.LONG, target_length=420)
    plan = generate_script(
        long_brief, channel_settings(channel), MockLLM(), VideoFormat.LONG
    )

    assert plan.source == "template"
    assert plan.aspect_ratio == LONG_ASPECT
    assert len(plan.scenes) >= 5
    assert 300 <= plan.total_duration <= 720
    assert abs(plan.total_duration - 420) < 0.01
    assert len(plan.chapters) >= 2
    assert plan.chapters[0].start_seconds == 0
    assert plan.chapters[-1].start_seconds < plan.total_duration


def test_target_length_is_clamped_to_product_range(brief_factory, channel: Channel) -> None:
    too_short = brief_factory(video_format=VideoFormat.SHORT, target_length=5)
    plan = generate_script(
        too_short,
        channel_settings(channel),
        MockLLM(responses=[VALID_JSON]),
        VideoFormat.SHORT,
    )
    assert plan.total_duration == 30

    too_long = brief_factory(video_format=VideoFormat.LONG, target_length=5000)
    plan = normalize_plan(
        template_script(too_long, channel_settings(channel), VideoFormat.LONG),
        too_long,
        VideoFormat.LONG,
    )
    assert plan.total_duration == 720


def test_parse_json_object_handles_fences_and_trailing_commas() -> None:
    payload, repaired = parse_json_object('```json\n{"scenes": [],}\n```')
    assert payload == {"scenes": []}
    assert repaired is True

    payload, repaired = parse_json_object('{"scenes": []}')
    assert payload == {"scenes": []}
    assert repaired is False

    payload, repaired = parse_json_object("no json here")
    assert payload is None
    assert repaired is False
