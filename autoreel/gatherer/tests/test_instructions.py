"""Daily instructions steer the Gatherer without bypassing verification."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from shared.db.models import Channel, DailyInstruction
from shared.providers.mock import MockLLM

from app.angle import generate_angle, template_angle
from app.research import todays_instruction

NOW = datetime(2026, 5, 1, 12, 0, tzinfo=timezone.utc)


def _channel() -> Channel:
    return Channel(name="Space Desk", niche="space", audience="curious viewers", tone="calm")


def test_template_angle_includes_instruction() -> None:
    angle = template_angle("Black holes", _channel(), [], instruction="Focus on JWST findings")
    assert "JWST findings" in angle.angle


def test_llm_prompt_includes_instruction() -> None:
    llm = MockLLM(responses=['{"hook": "h", "angle": "a"}'])
    asyncio.run(
        generate_angle(
            "Black holes", _channel(), [], llm=llm, instruction="Only use NASA sources"
        )
    )
    assert "Only use NASA sources" in llm.calls[0]


def test_todays_instruction_reads_channel_and_global(db: Session) -> None:
    channel = Channel(name="Space Desk", niche="space")
    db.add(channel)
    db.commit()
    db.refresh(channel)

    db.add_all(
        [
            DailyInstruction(
                channel_id=channel.id, content="Channel note", instruction_date=NOW.date()
            ),
            DailyInstruction(channel_id=None, content="Global note", instruction_date=NOW.date()),
            DailyInstruction(
                channel_id=channel.id,
                content="Old note",
                instruction_date=NOW.date() - timedelta(days=1),
            ),
        ]
    )
    db.commit()

    text = todays_instruction(db, channel.id, NOW)
    assert text is not None
    assert "Channel note" in text
    assert "Global note" in text
    assert "Old note" not in text
