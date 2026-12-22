"""``brief.json`` -- the Gatherer's research handoff to the Creator."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import Field, HttpUrl, model_validator

from shared.schemas.common import ClaimConfidence, ContractModel, VideoFormat


class KeyFact(ContractModel):
    """One claim the script may use, with its supporting sources."""

    claim: str = Field(min_length=1, max_length=2000)
    sources: list[HttpUrl] = Field(default_factory=list)
    confidence: ClaimConfidence = ClaimConfidence.UNCONFIRMED

    @model_validator(mode="after")
    def _confirmed_claims_need_two_sources(self) -> "KeyFact":
        if self.confidence is ClaimConfidence.CONFIRMED and len(self.sources) < 2:
            raise ValueError("A confirmed claim requires at least two independent sources")
        return self


class Brief(ContractModel):
    """Everything the Creator needs, and nothing it must research itself."""

    brief_id: UUID
    channel_id: UUID
    format: VideoFormat
    topic: str = Field(min_length=1, max_length=500)
    angle: str = Field(min_length=1, max_length=2000)
    hook: str = Field(min_length=1, max_length=500)
    key_facts: list[KeyFact] = Field(min_length=1)
    tone: str = Field(min_length=1, max_length=200)
    target_length: int = Field(gt=0, description="Target duration in seconds")
    visual_suggestions: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    hashtags: list[str] = Field(default_factory=list)
    risk_notes: list[str] = Field(default_factory=list)
    trend_score: float = Field(ge=0, le=100)
    deadline: datetime

    @model_validator(mode="after")
    def _deadline_must_be_timezone_aware(self) -> "Brief":
        if self.deadline.tzinfo is None:
            raise ValueError("deadline must be timezone-aware (UTC)")
        return self
