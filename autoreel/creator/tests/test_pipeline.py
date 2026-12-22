"""Full pipeline with mock providers: valid manifest, audit and resumability."""

from __future__ import annotations

from shared.db.models import AuditLog, Video
from shared.handoff import READY_TEST, job_key, read_model
from shared.schemas import Manifest
from shared.schemas.common import VideoFormat
from shared.state_machine import JobState
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.pipeline.files import read_stage_log
from app.pipeline.models import STAGE_ORDER, Stage
from app.repository import latest_video


def test_full_short_pipeline_produces_valid_manifest(
    production_factory, job, brief, providers, storage, db: Session
) -> None:
    production = production_factory(job, brief, providers)
    result = production.run()

    db.refresh(job)
    assert job.status == JobState.CREATED
    assert result.created is True
    assert result.manifest_key == job_key(READY_TEST, job.id, "manifest.json")

    for filename in ("video.mp4", "thumbnail.jpg", "script.json", "manifest.json"):
        assert storage.exists(job_key(READY_TEST, job.id, filename)), filename

    manifest = read_model(storage, result.manifest_key, Manifest)
    assert manifest.job_id == job.id
    assert manifest.channel_id == brief.channel_id
    assert manifest.format is VideoFormat.SHORT
    assert manifest.ai_disclosure is True
    assert 1 <= len(manifest.title) <= 100
    assert manifest.hashtags
    assert manifest.scheduled_at.tzinfo is not None

    video = latest_video(db, job.id)
    assert video is not None
    assert video.file_url.endswith("video.mp4")
    assert video.thumbnail_url.endswith("thumbnail.jpg")
    assert video.script["scenes"]
    assert video.metadata_["title_variants"]

    audit = db.scalar(
        select(AuditLog).where(
            AuditLog.entity_id == str(job.id), AuditLog.action == "job.transition"
        )
    )
    assert audit is not None
    assert audit.actor == "creator"
    assert audit.details["from_state"] == "CREATING"
    assert audit.details["to_state"] == "CREATED"

    stage_log = read_stage_log(production.work_dir)
    assert [entry["stage"] for entry in stage_log] == [stage.value for stage in STAGE_ORDER]


def test_pipeline_can_resume_at_a_later_stage(
    production_factory, job, brief, providers, db: Session
) -> None:
    first = production_factory(job, brief, providers)
    for stage in (Stage.SCRIPT, Stage.VOICE, Stage.VISUALS, Stage.CAPTIONS):
        first.run_stage(stage)

    # A worker restart loses in-memory state; artifacts on disk are enough.
    resumed = production_factory(job, brief, providers)
    for stage in (Stage.ASSEMBLE, Stage.METADATA, Stage.HANDOFF):
        resumed.run_stage(stage)

    db.refresh(job)
    assert job.status == JobState.CREATED
    assert resumed.result().created is True


def test_assembly_and_metadata_use_mock_adapters(
    production_factory, job, brief, providers, storage
) -> None:
    production = production_factory(job, brief, providers)
    production.run()

    video_path = storage.local_path(job_key(READY_TEST, job.id, "video.mp4"))
    assert video_path is not None
    assert b"assembler" in video_path.read_bytes()

    ledger = production.work_dir / "assets_ledger.json"
    assert ledger.is_file()
    assert "generated (mock)" in ledger.read_text(encoding="utf-8")

    captions = production.work_dir / "captions" / "captions.srt"
    assert captions.is_file()


def test_video_row_is_updated_not_duplicated(
    production_factory, job, brief, providers, db: Session
) -> None:
    production_factory(job, brief, providers).run()
    # Re-running handoff is idempotent and keeps a single Video row.
    production_factory(job, brief, providers).run_stage(Stage.HANDOFF)

    count = len(db.scalars(select(Video).where(Video.job_id == job.id)).all())
    assert count == 1
