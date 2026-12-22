"""JSON contracts produced by Analytics.

``ChannelInsights`` is the learning-loop contract: it is written to
``insights/<channel_id>.json`` through ``shared.handoff.write_json`` and read
by the Gatherer (and later the Creator) with ``shared.handoff.read_json``.
``WeeklyReport`` is the payload behind ``reports/weekly-<date>.json``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class GroupMetrics(BaseModel):
    """Aggregated performance for one dimension value (topic, hook, ...)."""

    model_config = ConfigDict(extra="forbid")

    value: str
    sample_size: int
    avg_views: float
    avg_watch_time_seconds: float
    avg_ctr: float
    avg_engagement_rate: float
    score: float


class ChannelInsights(BaseModel):
    """Per-channel learning-loop payload (``insights/<channel_id>.json``)."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["channel_insights"] = "channel_insights"
    schema_version: int = 1
    channel_id: str
    generated_at: datetime
    sample_size: int
    window_days: int | None = None
    ranked_topics: list[GroupMetrics] = Field(default_factory=list)
    ranked_hooks: list[GroupMetrics] = Field(default_factory=list)
    ranked_lengths: list[GroupMetrics] = Field(default_factory=list)
    ranked_publish_hours: list[GroupMetrics] = Field(default_factory=list)
    best_topic: str | None = None
    best_hook: str | None = None
    best_length: str | None = None
    best_publish_hour: str | None = None
    recommendations: list[str] = Field(default_factory=list)


class ReportTotals(BaseModel):
    model_config = ConfigDict(extra="forbid")

    videos: int
    views: int
    watch_time_seconds: float
    likes: int
    comments: int
    avg_ctr: float
    avg_engagement_rate: float


class TopVideo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    video_id: str
    channel_id: str
    platform: str
    title: str
    views: int
    watch_time_seconds: float
    likes: int
    comments: int
    ctr: float
    engagement_rate: float
    score: float


class ChannelSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel_id: str
    name: str
    sample_size: int
    views: int
    avg_ctr: float
    avg_engagement_rate: float


class WeeklyReport(BaseModel):
    """Weekly performance digest (``reports/weekly-<date>.json``)."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["weekly_report"] = "weekly_report"
    schema_version: int = 1
    generated_at: datetime
    week_start: datetime
    week_end: datetime
    totals: ReportTotals
    channels: list[ChannelSummary] = Field(default_factory=list)
    top_videos: list[TopVideo] = Field(default_factory=list)
    best_hook: GroupMetrics | None = None
    best_topic: GroupMetrics | None = None
    best_length: GroupMetrics | None = None
    best_publish_hour: GroupMetrics | None = None
    recommendations: list[str] = Field(default_factory=list)
