"""Request/response models for the orchestrator API."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from shared.db.models import (
    AlertSeverity,
    BudgetScope,
    IdeaStatus,
    LoginStatus,
    UserRole,
    VideoStatus,
)
from shared.providers.base import ProviderCapability
from shared.schemas.common import Platform, VideoFormat
from shared.state_machine import JobState


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    role: UserRole
    is_active: bool
    created_at: datetime


class UserCreate(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=128)
    role: UserRole = UserRole.REVIEWER


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=128)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class PasswordResetRequest(BaseModel):
    new_password: str = Field(min_length=8, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserOut


class JobCreate(BaseModel):
    channel_id: UUID
    brief_id: UUID | None = None
    idempotency_key: str | None = Field(default=None, max_length=128)
    payload: dict[str, Any] = Field(default_factory=dict)


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    channel_id: UUID
    brief_id: UUID | None
    status: JobState
    retry_count: int
    idempotency_key: str
    last_error: str | None
    scheduled_for: datetime | None
    created_at: datetime
    updated_at: datetime


class JobTransitionRequest(BaseModel):
    target: JobState
    reason: str | None = Field(default=None, max_length=500)


class JobStats(BaseModel):
    total: int
    by_status: dict[str, int]
    pipeline: dict[str, int]


# ---------------------------------------------------------------------------
# P2: secrets vault, provider routing and cost reporting
# ---------------------------------------------------------------------------


class SecretUpsert(BaseModel):
    api_key: str = Field(min_length=1, max_length=4096)


class SecretOut(BaseModel):
    """Metadata only -- the key itself never leaves the vault."""

    model_config = ConfigDict(from_attributes=True)

    provider: str
    owner_agent: str
    key_version: int
    created_at: datetime
    rotated_at: datetime | None


class SecretValidation(BaseModel):
    valid: bool
    provider: str
    capability: ProviderCapability
    error: str | None = None


class ProviderConfigUpsert(BaseModel):
    primary_provider: str = Field(min_length=1, max_length=80)
    fallback_provider: str | None = Field(default=None, max_length=80)
    model: str = Field(default="", max_length=120)
    options: dict[str, Any] = Field(default_factory=dict)


class ProviderConfigOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    agent: str
    capability: ProviderCapability
    primary_provider: str
    fallback_provider: str | None
    model: str
    options: dict[str, Any]
    updated_at: datetime


class CostOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    job_id: UUID | None
    agent: str
    provider: str
    amount: Decimal
    currency: str
    description: str
    created_at: datetime


class CostSummary(BaseModel):
    items: list[CostOut]
    total_amount: Decimal
    by_agent: dict[str, Decimal]


# ---------------------------------------------------------------------------
# P6: kill switch, budgets, alerts, channels and audit
# ---------------------------------------------------------------------------


class KillSwitchState(BaseModel):
    engaged: bool
    reason: str = ""
    updated_at: str | None = None


class KillSwitchUpdate(BaseModel):
    engaged: bool
    reason: str = Field(default="", max_length=500)


class BudgetLimitUpsert(BaseModel):
    scope_type: BudgetScope
    scope_id: str = Field(min_length=1, max_length=80)
    daily_limit: Decimal = Field(gt=0)
    warn_ratio: float = Field(default=0.8, gt=0, le=1)
    hard_stop: bool = True


class BudgetLimitOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    scope_type: BudgetScope
    scope_id: str
    daily_limit: Decimal
    warn_ratio: float
    hard_stop: bool
    is_active: bool
    updated_at: datetime


class BudgetStatusOut(BaseModel):
    scope_type: str | None
    scope_id: str | None
    spent: Decimal
    limit: Decimal | None
    ratio: float
    level: str
    allowed: bool


class AlertOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    severity: AlertSeverity
    message: str
    details: dict[str, Any]
    created_at: datetime
    delivered_at: datetime | None
    acknowledged_at: datetime | None


class ChannelCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    niche: str = Field(min_length=1, max_length=160)
    audience: str = ""
    tone: str = ""
    language: str = Field(default="en", max_length=16)
    daily_quota: int = Field(default=1, ge=1)
    platform_targets: list[str] = Field(default_factory=list)
    banned_topics: list[str] = Field(default_factory=list)
    posting_schedule: dict[str, Any] = Field(default_factory=dict)
    brand_kit: dict[str, Any] = Field(default_factory=dict)
    voice: dict[str, Any] = Field(default_factory=dict)


class ChannelUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    niche: str | None = Field(default=None, min_length=1, max_length=160)
    audience: str | None = None
    tone: str | None = None
    language: str | None = Field(default=None, max_length=16)
    daily_quota: int | None = Field(default=None, ge=1)
    platform_targets: list[str] | None = None
    banned_topics: list[str] | None = None
    posting_schedule: dict[str, Any] | None = None
    brand_kit: dict[str, Any] | None = None
    voice: dict[str, Any] | None = None
    is_active: bool | None = None


class ChannelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    niche: str
    language: str
    daily_quota: int
    is_active: bool
    platform_targets: list[str]
    created_at: datetime
    updated_at: datetime


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    actor: str
    action: str
    entity_type: str
    entity_id: str
    details: dict[str, Any]
    created_at: datetime


class VideoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    job_id: UUID
    channel_id: UUID
    format: VideoFormat
    file_url: str
    thumbnail_url: str
    ai_disclosure: bool
    status: VideoStatus
    created_at: datetime


class ConnectedAccountCreate(BaseModel):
    platform: Platform
    profile_ref: str = Field(min_length=1, max_length=255)
    channel_id: UUID | None = None
    login_status: LoginStatus = LoginStatus.UNKNOWN


class ConnectedAccountUpdate(BaseModel):
    profile_ref: str | None = Field(default=None, min_length=1, max_length=255)
    channel_id: UUID | None = None
    login_status: LoginStatus | None = None


class ConnectedAccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    channel_id: UUID | None
    platform: Platform
    profile_ref: str
    login_status: LoginStatus
    last_checked_at: datetime | None
    created_at: datetime
    updated_at: datetime


class IdeaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    channel_id: UUID
    topic: str
    score: float
    sources: list[dict[str, Any]]
    status: IdeaStatus
    created_at: datetime
    updated_at: datetime


class IdeaUpdate(BaseModel):
    status: IdeaStatus


class DailyInstructionCreate(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    channel_id: UUID | None = None
    instruction_date: date | None = None


class DailyInstructionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    channel_id: UUID | None
    content: str
    instruction_date: date
    created_by: UUID | None
    is_active: bool
    created_at: datetime
    updated_at: datetime
