"""API request/response models for the Publisher service."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from shared.db.models import PublishStatus
from shared.schemas.common import Platform


class PublishRunResponse(BaseModel):
    """Result of a publish request (sync run or queued task)."""

    job_id: UUID
    status: str
    detail: str = ""
    url: str | None = None
    task_id: str | None = None
    publish_log_id: UUID | None = None
    steps: list[str] = []
    screenshots: list[str] = []
    attempts: int = 0


class PublishLogEntry(BaseModel):
    """One ``publish_logs`` row, without profile or credential data."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    job_id: UUID
    platform: Platform
    status: PublishStatus
    url: str | None
    screenshots: list[str]
    published_at: datetime | None
    created_at: datetime
