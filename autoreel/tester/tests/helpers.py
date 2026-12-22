"""Factories for hermetic tests: sample briefs, scripts, manifests and jobs."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.config import TesterSettings
from app.context import CheckContext
from shared.db.models import Channel, Job, Video
from shared.handoff import READY_TEST, brief_key, job_key, write_json, write_model
from shared.schemas import (
    Brief,
    ClaimConfidence,
    KeyFact,
    Manifest,
    Platform,
    VideoFormat,
)
from shared.state_machine import JobState
from shared.storage import HandoffStorage

SAMPLE_TITLE = "The Lighthouse Tides"
SAMPLE_NARRATION = (
    "The lighthouse keeper recorded the tides every morning. "
    "Historians still study his notebooks, and the harbor museum keeps the "
    "original logbook on display."
)
SAMPLE_DESCRIPTION = (
    "A short history of the lighthouse keeper who recorded the tides every morning."
)
SAMPLE_CLAIM = "The lighthouse keeper recorded the tides every morning."


def make_brief(
    channel_id: UUID,
    *,
    brief_id: UUID | None = None,
    risk_notes: list[str] | None = None,
    topic: str = "The lighthouse tides",
    claim: str = SAMPLE_CLAIM,
) -> Brief:
    return Brief(
        brief_id=brief_id or uuid4(),
        channel_id=channel_id,
        format=VideoFormat.SHORT,
        topic=topic,
        angle="A quiet history angle",
        hook="What did the keeper write down?",
        key_facts=[
            KeyFact(
                claim=claim,
                sources=["https://source-one.example/", "https://source-two.example/"],
                confidence=ClaimConfidence.CONFIRMED,
            )
        ],
        tone="calm",
        target_length=45,
        visual_suggestions=["waves"],
        keywords=["lighthouse"],
        hashtags=["#history"],
        risk_notes=list(risk_notes or []),
        trend_score=50.0,
        deadline=datetime.now(timezone.utc) + timedelta(days=1),
    )


def make_manifest(
    channel_id: UUID,
    job_id: UUID,
    *,
    title: str = SAMPLE_TITLE,
    description: str = SAMPLE_DESCRIPTION,
    hashtags: list[str] | None = None,
    ai_disclosure: bool = True,
    risk_notes: list[str] | None = None,
) -> Manifest:
    return Manifest(
        job_id=job_id,
        channel_id=channel_id,
        platform=Platform.YOUTUBE,
        format=VideoFormat.SHORT,
        title=title,
        description=description,
        hashtags=["#history", "#lighthouse"] if hashtags is None else hashtags,
        scheduled_at=datetime.now(timezone.utc) + timedelta(hours=1),
        ai_disclosure=ai_disclosure,
        risk_notes=list(risk_notes or []),
    )


def make_script(**overrides: Any) -> dict[str, Any]:
    script: dict[str, Any] = {
        "title": SAMPLE_TITLE,
        "narration": SAMPLE_NARRATION,
        "facts_used": [SAMPLE_CLAIM],
        "assets": [
            {
                "name": "waves.mp4",
                "license": "pexels",
                "source_url": "https://www.pexels.com/video/1",
            }
        ],
        "captions": True,
        "scenes": [{"index": 0, "start": 0.0, "end": 4.0}],
        "sources": ["https://example.org/lighthouse"],
        "synthetic": True,
    }
    script.update(overrides)
    return script


def write_media(
    storage: HandoffStorage,
    job_id: UUID,
    *,
    video: bool = True,
    thumbnail: bool = True,
) -> None:
    if video:
        storage.write_bytes(job_key(READY_TEST, job_id, "video.mp4"), b"placeholder video")
    if thumbnail:
        storage.write_bytes(job_key(READY_TEST, job_id, "thumbnail.jpg"), b"placeholder image")


def seed_job(
    db: Session,
    channel: Channel,
    *,
    status: JobState = JobState.TESTING,
    retry_count: int = 0,
    brief_id: UUID | None = None,
    payload: dict[str, Any] | None = None,
) -> Job:
    job = Job(
        channel_id=channel.id,
        brief_id=brief_id,
        status=status,
        retry_count=retry_count,
        idempotency_key=f"job-{uuid4()}",
        payload=payload or {},
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def seed_video(
    db: Session, job: Job, channel: Channel, *, script: dict[str, Any] | None = None
) -> Video:
    video = Video(
        job_id=job.id,
        channel_id=channel.id,
        script=script or {},
        metadata_={"title": SAMPLE_TITLE},
        ai_disclosure=True,
    )
    db.add(video)
    db.commit()
    db.refresh(video)
    return video


def seed_ready_job(
    db: Session,
    storage: HandoffStorage,
    channel: Channel,
    *,
    brief: Brief | None = None,
    script: dict[str, Any] | None = None,
    manifest: Manifest | None = None,
    status: JobState = JobState.TESTING,
    retry_count: int = 0,
    with_video: bool = True,
    with_thumbnail: bool = True,
    with_video_row: bool = True,
) -> dict[str, Any]:
    """Create a job plus its ``ready_test`` handoff files and media."""
    brief = brief or make_brief(channel.id)
    script = make_script() if script is None else script
    write_model(storage, brief_key(brief.brief_id), brief)
    job = seed_job(
        db,
        channel,
        status=status,
        retry_count=retry_count,
        brief_id=brief.brief_id,
    )
    manifest = manifest or make_manifest(channel.id, job.id)
    write_model(storage, job_key(READY_TEST, job.id, "manifest.json"), manifest)
    write_json(storage, job_key(READY_TEST, job.id, "script.json"), script)
    write_media(storage, job.id, video=with_video, thumbnail=with_thumbnail)
    if with_video_row:
        seed_video(db, job, channel, script=script)
    return {"job": job, "manifest": manifest, "script": script, "brief": brief}


def make_context(
    *,
    storage: HandoffStorage,
    db: Session | None = None,
    settings: TesterSettings | None = None,
    brief: Brief | None = None,
    script: dict[str, Any] | None = None,
    manifest: Manifest | None = None,
    job: Job | None = None,
    channel: Channel | None = None,
    llm: Any = None,
    video: bool = True,
    thumbnail: bool = True,
    job_id: UUID | None = None,
) -> CheckContext:
    """Hand-build a CheckContext for unit-testing one check."""
    resolved_job_id = job_id or (job.id if job is not None else uuid4())
    channel_id = channel.id if channel is not None else uuid4()
    resolved_manifest = manifest or make_manifest(channel_id, resolved_job_id)
    resolved_script = make_script() if script is None else script
    write_media(storage, resolved_job_id, video=video, thumbnail=thumbnail)
    return CheckContext(
        job_id=resolved_job_id,
        manifest=resolved_manifest,
        script=resolved_script,
        storage=storage,
        brief=brief,
        job=job,
        channel=channel,
        settings=settings or TesterSettings(),
        db=db,
        llm=llm,
        video_key=job_key(READY_TEST, resolved_job_id, "video.mp4"),
        thumbnail_key=job_key(READY_TEST, resolved_job_id, "thumbnail.jpg"),
    )
