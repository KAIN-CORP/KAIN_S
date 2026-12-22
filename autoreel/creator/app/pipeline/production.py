"""The production pipeline: one class owning the job work directory.

Each stage reads the artifacts produced by earlier stages from disk and writes
its own. That makes every stage independently retryable (a Celery task can
re-enter at any stage) and makes remediation ("regenerate only the failing
parts") a matter of choosing which stages to re-run.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter
from sqlalchemy.orm import Session

from shared.db.models import Job
from shared.handoff import READY_TEST, job_key
from shared.schemas import Brief
from shared.state_machine import JobState
from shared.storage import HandoffStorage

from app.channel import ChannelSettings
from app.config import CreatorSettings
from app.pipeline.assemble import (
    Assembler,
    AssemblyInput,
    SceneMedia,
    build_assembler,
)
from app.pipeline.captions import Captioner, build_captioner, generate_captions
from app.pipeline.errors import CreatorStageError, MissingArtifactError
from app.pipeline.files import (
    append_stage_log,
    read_json_file,
    read_model_file,
    write_json_file,
    write_model_file,
)
from app.pipeline.handoff import write_handoff
from app.pipeline.metadata import generate_metadata
from app.pipeline.models import (
    STAGE_ORDER,
    CaptionsBundle,
    ProductionResult,
    SceneAudio,
    ScriptPlan,
    Stage,
    VideoMetadata,
    VisualLedger,
)
from app.pipeline.script import generate_script
from app.pipeline.visuals import generate_visuals
from app.pipeline.voice import synthesize_scenes
from app.providers import ProviderSet, build_provider_set
from app.repository import finalize_handoff, latest_video, upsert_video

logger = logging.getLogger("creator.pipeline.production")

_voice_adapter = TypeAdapter(list[SceneAudio])

SCRIPT_FILE = "script.json"
VOICE_FILE = "voice.json"
LEDGER_FILE = "assets_ledger.json"
CAPTIONS_FILE = "captions.json"
CAPTIONS_SRT = "captions.srt"
VIDEO_FILE = "video.mp4"
METADATA_FILE = "metadata.json"


class Production:
    """Runs (or resumes) the pipeline for one job."""

    def __init__(
        self,
        *,
        db: Session,
        job: Job,
        brief: Brief,
        channel: ChannelSettings,
        storage: HandoffStorage,
        settings: CreatorSettings,
        providers: ProviderSet | None = None,
        assembler: Assembler | None = None,
        captioner: Captioner | None = None,
    ) -> None:
        self.db = db
        self.job = job
        self.brief = brief
        self.channel = channel
        self.storage = storage
        self.settings = settings
        self.work_dir = Path(settings.work_dir) / str(job.id)
        self.work_dir.mkdir(parents=True, exist_ok=True)

        self._providers = providers
        self._assembler = assembler
        self._captioner = captioner
        self.executed: list[str] = []

    # ------------------------------------------------------------------ deps
    @property
    def providers(self) -> ProviderSet:
        if self._providers is None:
            self._providers = build_provider_set(self.db)
        return self._providers

    @property
    def assembler(self) -> Assembler:
        if self._assembler is None:
            self._assembler = build_assembler(self.settings)
        return self._assembler

    @property
    def captioner(self) -> Captioner:
        if self._captioner is None:
            self._captioner = build_captioner(self.settings)
        return self._captioner

    # -------------------------------------------------------------- artifacts
    def _read_script(self, requested_by: Stage) -> ScriptPlan:
        return read_model_file(self.work_dir / SCRIPT_FILE, ScriptPlan, requested_by)

    def _read_voice(self, requested_by: Stage) -> list[SceneAudio]:
        payload = read_json_file(self.work_dir / VOICE_FILE)
        if payload is None:
            raise MissingArtifactError(requested_by, f"missing upstream artifact {VOICE_FILE}")
        return _voice_adapter.validate_python(payload)

    def _read_ledger(self) -> VisualLedger:
        return read_model_file(self.work_dir / LEDGER_FILE, VisualLedger, Stage.ASSEMBLE)

    def _read_metadata(self) -> VideoMetadata:
        return read_model_file(self.work_dir / METADATA_FILE, VideoMetadata, Stage.HANDOFF)

    # ----------------------------------------------------------------- stages
    def _stage_script(self) -> ScriptPlan:
        plan = generate_script(self.brief, self.channel, self.providers.llm, self.brief.format)
        write_model_file(self.work_dir / SCRIPT_FILE, plan)
        return plan

    def _stage_voice(self) -> list[SceneAudio]:
        script = self._read_script(Stage.VOICE)
        audio = synthesize_scenes(
            script, self.providers.tts, self.channel, self.work_dir / "audio"
        )
        write_json_file(
            self.work_dir / VOICE_FILE, [item.model_dump(mode="json") for item in audio]
        )
        return audio

    def _stage_visuals(self) -> VisualLedger:
        script = self._read_script(Stage.VISUALS)
        ledger = generate_visuals(
            script, self.providers.video, self.providers.image, self.work_dir / "visuals"
        )
        write_model_file(self.work_dir / LEDGER_FILE, ledger)
        return ledger

    def _stage_captions(self) -> CaptionsBundle:
        script = self._read_script(Stage.CAPTIONS)
        audio = self._read_voice(Stage.CAPTIONS)
        captions_dir = self.work_dir / "captions"
        bundle = generate_captions(script, audio, self.captioner, captions_dir)
        write_model_file(self.work_dir / CAPTIONS_FILE, bundle)
        return bundle

    def _stage_assemble(self) -> Path:
        script = self._read_script(Stage.ASSEMBLE)
        audio_by_scene = {item.scene_index: item for item in self._read_voice(Stage.ASSEMBLE)}
        ledger_by_scene = {entry.scene_index: entry for entry in self._read_ledger().entries}

        scenes: list[SceneMedia] = []
        for scene in script.scenes:
            asset = ledger_by_scene.get(scene.index)
            audio = audio_by_scene.get(scene.index)
            if asset is None or audio is None:
                raise MissingArtifactError(
                    Stage.ASSEMBLE, f"missing media for scene {scene.index}"
                )
            scenes.append(
                SceneMedia(
                    scene_index=scene.index,
                    visual_path=Path(asset.path),
                    visual_kind=asset.kind,
                    audio_path=Path(audio.path),
                    duration=scene.duration_seconds,
                )
            )

        srt_path = self.work_dir / "captions" / CAPTIONS_SRT
        assembly = AssemblyInput(
            scenes=tuple(scenes),
            captions_path=srt_path if srt_path.is_file() else None,
            aspect_ratio=script.aspect_ratio,
            format=script.format,
        )
        return self.assembler.assemble(assembly, self.work_dir / VIDEO_FILE)

    def _stage_metadata(self) -> VideoMetadata:
        script = self._read_script(Stage.METADATA)
        metadata = generate_metadata(
            self.brief,
            script,
            self.channel,
            self.providers.image,
            self.work_dir / "thumbnail",
        )
        write_model_file(self.work_dir / METADATA_FILE, metadata)
        return metadata

    def _stage_handoff(self) -> Any:
        script = self._read_script(Stage.HANDOFF)
        metadata = self._read_metadata()
        files = write_handoff(
            self.storage,
            self.job,
            self.brief,
            self.channel,
            script,
            metadata,
            self.work_dir / VIDEO_FILE,
            Path(metadata.thumbnail_path),
        )
        video = upsert_video(
            self.db,
            self.job,
            format=self.brief.format,
            file_url=files.video_key,
            thumbnail_url=files.thumbnail_key,
            script=script.model_dump(mode="json"),
            metadata=metadata.model_dump(mode="json"),
        )
        finalize_handoff(self.db, self.job, video=video, manifest_key=files.manifest_key)
        return files

    def _stage_methods(self) -> dict[Stage, Any]:
        return {
            Stage.SCRIPT: self._stage_script,
            Stage.VOICE: self._stage_voice,
            Stage.VISUALS: self._stage_visuals,
            Stage.CAPTIONS: self._stage_captions,
            Stage.ASSEMBLE: self._stage_assemble,
            Stage.METADATA: self._stage_metadata,
            Stage.HANDOFF: self._stage_handoff,
        }

    # ------------------------------------------------------------------ runner
    def run_stage(self, stage: Stage, *, reason: str = "initial") -> Any:
        """Execute one stage, wrapping unexpected failures for Celery retry."""
        method = self._stage_methods()[Stage(stage)]
        try:
            result = method()
        except CreatorStageError:
            logger.exception(
                "creator_stage_failed",
                extra={"job_id": str(self.job.id), "stage": Stage(stage).value, "reason": reason},
            )
            raise
        except Exception as exc:
            logger.exception(
                "creator_stage_failed",
                extra={"job_id": str(self.job.id), "stage": Stage(stage).value, "reason": reason},
            )
            raise CreatorStageError(stage, f"{type(exc).__name__}: {exc}") from exc

        self.executed.append(Stage(stage).value)
        append_stage_log(self.work_dir, Stage(stage), reason)
        logger.info(
            "creator_stage_completed",
            extra={"job_id": str(self.job.id), "stage": Stage(stage).value, "reason": reason},
        )
        return result

    def run(self, *, reason: str = "initial") -> ProductionResult:
        """Run the full pipeline in order."""
        for stage in STAGE_ORDER:
            self.run_stage(stage, reason=reason)
        return self.result()

    def run_stages(self, stages: list[Stage], *, reason: str = "remediation") -> ProductionResult:
        """Run only the requested stages, in pipeline order."""
        wanted = {Stage(stage) for stage in stages}
        for stage in STAGE_ORDER:
            if stage in wanted:
                self.run_stage(stage, reason=reason)
        return self.result()

    def result(self) -> ProductionResult:
        video = latest_video(self.db, self.job.id)
        return ProductionResult(
            job_id=self.job.id,
            status=JobState(self.job.status),
            created=Stage.HANDOFF.value in self.executed,
            manifest_key=job_key(READY_TEST, self.job.id, "manifest.json"),
            video_id=video.id if video is not None else None,
            stages=list(self.executed),
        )
