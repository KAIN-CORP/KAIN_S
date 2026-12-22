"""``manifest.json`` -- the publish contract handed to the Publisher."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import Field, model_validator

from shared.schemas.common import ContractModel, ManifestStatus, Platform, VideoFormat


class Manifest(ContractModel):
    """Describes a finished video and exactly how/where to publish it."""

    job_id: UUID
    channel_id: UUID
    platform: Platform
    format: VideoFormat
    title: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=5000)
    hashtags: list[str] = Field(default_factory=list)
    scheduled_at: datetime
    ai_disclosure: bool = True
    risk_notes: list[str] = Field(default_factory=list)
    status: ManifestStatus = ManifestStatus.DRAFT

    @model_validator(mode="after")
    def _scheduled_at_must_be_timezone_aware(self) -> "Manifest":
        if self.scheduled_at.tzinfo is None:
            raise ValueError("scheduled_at must be timezone-aware (UTC)")
        return self
