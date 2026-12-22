"""API request/response models for the Gatherer service."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from shared.db.models import BriefStatus, IdeaStatus
from shared.schemas import Brief


class ResearchRunRequest(BaseModel):
    channel_id: UUID


class ResearchRunResponse(BaseModel):
    status: str
    channel_id: UUID
    reason: str | None = None
    task_id: str | None = None
    idea_id: UUID | None = None
    brief_id: UUID | None = None
    job_id: UUID | None = None
    topic: str | None = None
    trend_score: float | None = None


class IdeaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    channel_id: UUID
    topic: str
    score: float
    status: IdeaStatus
    sources: list[dict[str, Any]]
    created_at: datetime


class BriefRecordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    channel_id: UUID
    idea_id: UUID | None
    status: BriefStatus
    payload: Brief
    created_at: datetime
