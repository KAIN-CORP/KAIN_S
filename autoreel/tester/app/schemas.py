"""Request/response models for the Tester API."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from shared.schemas import TestCheck, Verdict
from shared.schemas.test_report import DISCLAIMER
from shared.state_machine import JobState


class TestRunOut(BaseModel):
    """Result of a synchronous test run."""

    job_id: UUID
    overall: Verdict
    checks: list[TestCheck]
    fix_instructions: list[str]
    disclaimer: str = DISCLAIMER
    decision: str
    job_status: JobState
    review_required: bool
    ready_manifest_key: str | None = None


class TestQueuedOut(BaseModel):
    """Result of an asynchronously queued test run."""

    job_id: UUID
    status: Literal["queued"] = "queued"
    task: str = "tester.tasks.run_tests"


class TestReportOut(BaseModel):
    """The persisted report for one job."""

    job_id: UUID
    checks: list[TestCheck]
    overall: Verdict
    fix_instructions: list[str]
    disclaimer: str = DISCLAIMER


class ReviewItemOut(BaseModel):
    """A pending human-review item with its job/video summary."""

    id: UUID
    job_id: UUID
    reason: str
    status: str
    created_at: datetime
    job_status: JobState
    retry_count: int
    video_id: UUID | None = None
    video_title: str | None = None


class ReviewDecisionIn(BaseModel):
    """A human's approve/reject decision."""

    decision: Literal["approve", "reject"]
    notes: str = Field(default="", max_length=2000)
    reviewer_id: UUID | None = None


class ReviewDecisionOut(BaseModel):
    """Outcome of a human decision."""

    job_id: UUID
    job_status: JobState
    review_status: str
    manifest_key: str | None = None
    notes: str = ""
