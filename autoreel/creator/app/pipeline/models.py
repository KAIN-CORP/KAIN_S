"""Typed artifacts exchanged between pipeline stages.

Everything here is a Pydantic model so each stage can persist its output as
JSON in the job work directory and the next stage can validate it back. The
handoff contracts (Brief, Manifest, TestReport) live in ``shared.schemas``.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from shared.schemas.common import VideoFormat
from shared.state_machine import JobState


class Stage(StrEnum):
    """One retryable step of the production pipeline."""

    SCRIPT = "script"
    VOICE = "voice"
    VISUALS = "visuals"
    CAPTIONS = "captions"
    ASSEMBLE = "assemble"
    METADATA = "metadata"
    HANDOFF = "handoff"


STAGE_ORDER: tuple[Stage, ...] = (
    Stage.SCRIPT,
    Stage.VOICE,
    Stage.VISUALS,
    Stage.CAPTIONS,
    Stage.ASSEMBLE,
    Stage.METADATA,
    Stage.HANDOFF,
)


class Scene(BaseModel):
    """One narrated beat with its visual prompt and duration."""

    index: int = Field(ge=0)
    narration: str = Field(min_length=1)
    visual_prompt: str = Field(min_length=1)
    duration_seconds: float = Field(gt=0)
    chapter: str | None = None


class Chapter(BaseModel):
    """A long-form chapter marker on the timeline."""

    title: str = Field(min_length=1)
    start_seconds: float = Field(ge=0)


class ScriptPlan(BaseModel):
    """Validated script, ready for voice/visuals.

    ``source`` records how the plan was obtained: ``llm``, ``llm-repaired`` or
    ``template`` (deterministic fallback).
    """

    format: VideoFormat
    aspect_ratio: str
    hook: str
    scenes: list[Scene] = Field(min_length=1)
    chapters: list[Chapter] = Field(default_factory=list)
    total_duration: float = Field(gt=0)
    source: str = "llm"


class SceneAudio(BaseModel):
    """TTS output for one scene."""

    scene_index: int
    path: str
    duration_seconds: float
    voice: str


class AssetLicense(BaseModel):
    """Provenance for one generated or stock asset (the license ledger)."""

    scene_index: int
    kind: str  # video | image | thumbnail
    path: str
    mime_type: str
    license: str
    provider: str
    source_url: str | None = None
    cost: str = "0"


class VisualLedger(BaseModel):
    entries: list[AssetLicense] = Field(default_factory=list)
    total_cost: str = "0"


class WordTiming(BaseModel):
    word: str
    start: float
    end: float


class SceneCaptions(BaseModel):
    scene_index: int
    words: list[WordTiming] = Field(default_factory=list)


class CaptionsBundle(BaseModel):
    scenes: list[SceneCaptions] = Field(default_factory=list)
    source: str = "mock"


class VideoMetadata(BaseModel):
    """Title variants, description, hashtags and thumbnail provenance."""

    title: str
    title_variants: list[str] = Field(default_factory=list)
    description: str = ""
    hashtags: list[str] = Field(default_factory=list)
    thumbnail_prompt: str = ""
    thumbnail_path: str = ""
    thumbnail_provider: str = ""
    thumbnail_license: str = ""


class ProductionResult(BaseModel):
    """Outcome of one production (or remediation) run."""

    job_id: UUID
    status: JobState
    created: bool
    manifest_key: str | None = None
    video_id: UUID | None = None
    stages: list[str] = Field(default_factory=list)
    noop: bool = False

    def as_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")
