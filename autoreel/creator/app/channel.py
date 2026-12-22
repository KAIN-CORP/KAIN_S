"""Channel-level creative settings consumed by the pipeline.

The ``channels`` table is owned by the orchestrator; Creator only reads it.
Channel settings drive tone, language, voice and thumbnail branding.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from shared.db.models import Channel


@dataclass(frozen=True, slots=True)
class ChannelSettings:
    """Immutable snapshot of the fields the Creator pipeline needs."""

    channel_id: UUID
    name: str
    niche: str
    tone: str
    language: str
    voice: dict[str, Any] = field(default_factory=dict)
    brand_kit: dict[str, Any] = field(default_factory=dict)
    platform_targets: tuple[str, ...] = ()

    @property
    def voice_id(self) -> str:
        """Stable voice identifier used for TTS (never a secret)."""
        for key in ("voice_id", "voice", "name", "id"):
            value = self.voice.get(key)
            if value:
                return str(value)
        return f"{self.name.lower().replace(' ', '-')}-default"

    @property
    def primary_color(self) -> str:
        return str(self.brand_kit.get("primary_color") or "#111827")

    @property
    def font_family(self) -> str:
        return str(self.brand_kit.get("font") or "Inter")


def channel_settings(channel: Channel) -> ChannelSettings:
    """Snapshot a ``Channel`` ORM row."""
    return ChannelSettings(
        channel_id=channel.id,
        name=channel.name,
        niche=channel.niche,
        tone=channel.tone or "neutral",
        language=channel.language or "en",
        voice=dict(channel.voice or {}),
        brand_kit=dict(channel.brand_kit or {}),
        platform_targets=tuple(channel.platform_targets or ()),
    )
