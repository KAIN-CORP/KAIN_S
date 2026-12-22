"""API request/response models for the Creator service."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from shared.db.models import Job, Video, VideoStatus
from shared.schemas.common import VideoFormat
from shared.state_machine import JobState


class JobSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: JobState
    retry_count: int
    channel_id: UUID
    brief_id: UUID | None = None
    last_error: str | None = None


class VideoSummary(BaseModel):
    id: UUID
    job_id: UUID
    format: VideoFormat
    file_url: str
    thumbnail_url: str
    status: VideoStatus
    ai_disclosure: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)


class VideoDetail(BaseModel):
    job: JobSummary
    video: VideoSummary | None = None


class ProduceResponse(BaseModel):
    job_id: UUID
    status: JobState
    task_id: str | None = None
    created: bool | None = None
    manifest_key: str | None = None
    video: VideoSummary | None = None


def job_summary(job: Job) -> JobSummary:
    return JobSummary.model_validate(job)


def video_summary(video: Video | None) -> VideoSummary | None:
    if video is None:
        return None
    return VideoSummary(
        id=video.id,
        job_id=video.job_id,
        format=video.format,
        file_url=video.file_url,
        thumbnail_url=video.thumbnail_url,
        status=video.status,
        ai_disclosure=video.ai_disclosure,
        metadata=dict(video.metadata_ or {}),
    )
