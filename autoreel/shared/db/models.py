"""SQLAlchemy 2.0 models for every core AutoReel table.

The models are portable (SQLite in tests, PostgreSQL in production). JSON
columns become ``JSONB`` on PostgreSQL. pgvector columns are added in P5.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from shared.db.base import (
    Base,
    JSONType,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    enum_type,
    utcnow,
)
from shared.providers.base import ProviderCapability
from shared.schemas.common import Platform, Verdict, VideoFormat
from shared.state_machine import JobState


class UserRole(StrEnum):
    OWNER = "owner"
    REVIEWER = "reviewer"


class LoginStatus(StrEnum):
    LOGGED_IN = "logged_in"
    LOGGED_OUT = "logged_out"
    EXPIRED = "expired"
    CAPTCHA = "captcha"
    UNKNOWN = "unknown"


class IdeaStatus(StrEnum):
    NEW = "new"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    USED = "used"


class BriefStatus(StrEnum):
    DRAFT = "draft"
    READY = "ready"
    CONSUMED = "consumed"


class VideoStatus(StrEnum):
    CREATED = "created"
    APPROVED = "approved"
    REJECTED = "rejected"
    ARCHIVED = "archived"


class PublishStatus(StrEnum):
    STARTED = "started"
    PUBLISHED = "published"
    FAILED = "failed"


class ReviewStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    RESOLVED = "resolved"


class BudgetScope(StrEnum):
    GLOBAL = "global"
    AGENT = "agent"
    CHANNEL = "channel"


class AlertSeverity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(320), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        enum_type(UserRole, "user_role"), default=UserRole.REVIEWER, nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Channel(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "channels"

    name: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    niche: Mapped[str] = mapped_column(String(160), nullable=False)
    audience: Mapped[str] = mapped_column(Text, default="", nullable=False)
    tone: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    banned_topics: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    brand_kit: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    voice: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    posting_schedule: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    daily_quota: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    platform_targets: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class ConnectedAccount(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "connected_accounts"
    __table_args__ = (UniqueConstraint("platform", "profile_ref"),)

    channel_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("channels.id", ondelete="SET NULL"), nullable=True, index=True
    )
    platform: Mapped[Platform] = mapped_column(
        enum_type(Platform, "platform"), nullable=False
    )
    profile_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    login_status: Mapped[LoginStatus] = mapped_column(
        enum_type(LoginStatus, "login_status"), default=LoginStatus.UNKNOWN, nullable=False
    )
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Secret(UUIDPrimaryKeyMixin, Base):
    """AES-GCM encrypted provider key. Plaintext never leaves the vault service."""

    __tablename__ = "secrets"
    __table_args__ = (UniqueConstraint("provider", "owner_agent"),)

    provider: Mapped[str] = mapped_column(String(80), nullable=False)
    owner_agent: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    encrypted_value: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    nonce: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    key_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Idea(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "ideas"
    __table_args__ = (Index("ix_ideas_channel_status", "channel_id", "status"),)

    channel_id: Mapped[UUID] = mapped_column(
        ForeignKey("channels.id", ondelete="CASCADE"), nullable=False
    )
    topic: Mapped[str] = mapped_column(String(500), nullable=False)
    score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    sources: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)
    status: Mapped[IdeaStatus] = mapped_column(
        enum_type(IdeaStatus, "idea_status"), default=IdeaStatus.NEW, nullable=False
    )


class BriefRecord(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Persisted copy of ``brief.json`` (validated by :class:`shared.schemas.Brief`)."""

    __tablename__ = "briefs"

    idea_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("ideas.id", ondelete="SET NULL"), nullable=True
    )
    channel_id: Mapped[UUID] = mapped_column(
        ForeignKey("channels.id", ondelete="CASCADE"), nullable=False, index=True
    )
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    status: Mapped[BriefStatus] = mapped_column(
        enum_type(BriefStatus, "brief_status"), default=BriefStatus.DRAFT, nullable=False
    )


class Job(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_channel_status", "channel_id", "status"),)

    channel_id: Mapped[UUID] = mapped_column(
        ForeignKey("channels.id", ondelete="CASCADE"), nullable=False
    )
    brief_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("briefs.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[JobState] = mapped_column(
        enum_type(JobState, "job_state"), default=JobState.IDEA, nullable=False, index=True
    )
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Video(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "videos"

    job_id: Mapped[UUID] = mapped_column(
        ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    channel_id: Mapped[UUID] = mapped_column(
        ForeignKey("channels.id", ondelete="CASCADE"), nullable=False, index=True
    )
    format: Mapped[VideoFormat] = mapped_column(
        enum_type(VideoFormat, "video_format"), default=VideoFormat.SHORT, nullable=False
    )
    file_url: Mapped[str] = mapped_column(String(1024), default="", nullable=False)
    thumbnail_url: Mapped[str] = mapped_column(String(1024), default="", nullable=False)
    script: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSONType, default=dict, nullable=False)
    ai_disclosure: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    status: Mapped[VideoStatus] = mapped_column(
        enum_type(VideoStatus, "video_status"), default=VideoStatus.CREATED, nullable=False
    )


class TestReportRecord(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "test_reports"

    job_id: Mapped[UUID] = mapped_column(
        ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    checks: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)
    overall: Mapped[Verdict] = mapped_column(enum_type(Verdict, "verdict"), nullable=False)
    fix_instructions: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class PublishLog(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "publish_logs"

    job_id: Mapped[UUID] = mapped_column(
        ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    platform: Mapped[Platform] = mapped_column(enum_type(Platform, "platform"), nullable=False)
    url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    screenshots: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    status: Mapped[PublishStatus] = mapped_column(
        enum_type(PublishStatus, "publish_status"), default=PublishStatus.STARTED, nullable=False
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class AnalyticsSnapshot(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "analytics"

    video_id: Mapped[UUID] = mapped_column(
        ForeignKey("videos.id", ondelete="CASCADE"), nullable=False, index=True
    )
    platform: Mapped[Platform] = mapped_column(enum_type(Platform, "platform"), nullable=False)
    views: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    watch_time_seconds: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    likes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    comments: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    ctr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    snapshot_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class CostLog(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "cost_logs"

    job_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    agent: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(80), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="USD", nullable=False)
    description: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, index=True
    )


class AuditLog(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "audit_log"

    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    action: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(80), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, index=True
    )


class ReviewQueueItem(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "review_queue"

    job_id: Mapped[UUID] = mapped_column(
        ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    reason: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[ReviewStatus] = mapped_column(
        enum_type(ReviewStatus, "review_status"), default=ReviewStatus.PENDING, nullable=False
    )
    assigned_to: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AgentProviderConfig(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Primary/fallback provider routing for one agent capability."""

    __tablename__ = "agent_provider_configs"
    __table_args__ = (UniqueConstraint("agent", "capability"),)

    agent: Mapped[str] = mapped_column(String(80), nullable=False)
    capability: Mapped[ProviderCapability] = mapped_column(
        enum_type(ProviderCapability, "provider_capability"), nullable=False
    )
    primary_provider: Mapped[str] = mapped_column(String(80), nullable=False)
    fallback_provider: Mapped[str | None] = mapped_column(String(80), nullable=True)
    model: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    options: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)


class SystemSetting(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Key/value control-plane settings (kill switch and friends)."""

    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    value: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    updated_by: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class BudgetLimit(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Daily USD cap for the global, an agent or a channel scope."""

    __tablename__ = "budget_limits"
    __table_args__ = (UniqueConstraint("scope_type", "scope_id"),)

    scope_type: Mapped[BudgetScope] = mapped_column(
        enum_type(BudgetScope, "budget_scope"), nullable=False
    )
    scope_id: Mapped[str] = mapped_column(String(80), nullable=False)
    daily_limit: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    warn_ratio: Mapped[float] = mapped_column(Float, default=0.8, nullable=False)
    hard_stop: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class DailyInstruction(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Owner instruction for a channel (or all channels) on a given day.

    The Gatherer reads today's active rows and feeds them into its angle/brief
    prompt, so a note like "focus on space mysteries today" steers research
    without bypassing verification.
    """

    __tablename__ = "daily_instructions"

    channel_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("channels.id", ondelete="SET NULL"), nullable=True, index=True
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    instruction_date: Mapped[date] = mapped_column(
        Date, default=lambda: utcnow().date(), nullable=False, index=True
    )
    created_by: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class AlertEvent(UUIDPrimaryKeyMixin, Base):
    """Deduplicated operational alert (budget, stuck job, login expiry...)."""

    __tablename__ = "alert_events"

    code: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    severity: Mapped[AlertSeverity] = mapped_column(
        enum_type(AlertSeverity, "alert_severity"), nullable=False
    )
    message: Mapped[str] = mapped_column(Text, nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, index=True
    )
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
