"""P8 long-video pipeline: 16:9, 5-12 minutes, chapters, multiple scenes."""

from __future__ import annotations

from shared.handoff import READY_TEST, read_model
from shared.schemas import Manifest
from shared.schemas.common import VideoFormat
from shared.state_machine import JobState

from app.pipeline.models import ScriptPlan


def test_long_form_pipeline_has_chapters_and_long_manifest(
    brief_factory,
    store_brief,
    job_factory,
    production_factory,
    db,
    storage,
) -> None:
    long_brief = brief_factory(video_format=VideoFormat.LONG, target_length=420)
    store_brief(long_brief)
    long_job = job_factory(long_brief)

    production = production_factory(long_job, long_brief)
    result = production.run()

    db.refresh(long_job)
    assert long_job.status == JobState.CREATED

    script = ScriptPlan.model_validate_json(
        (production.work_dir / "script.json").read_text(encoding="utf-8")
    )
    assert script.format is VideoFormat.LONG
    assert script.aspect_ratio == "16:9"
    assert len(script.scenes) >= 5
    assert 300 <= script.total_duration <= 720
    assert len(script.chapters) >= 2
    assert script.chapters[0].start_seconds == 0
    assert script.chapters[-1].start_seconds < script.total_duration
    assert all(scene.chapter for scene in script.scenes)

    manifest = read_model(storage, result.manifest_key, Manifest)
    assert manifest.format is VideoFormat.LONG
    assert manifest.job_id == long_job.id
    assert 1 <= len(manifest.title) <= 100
