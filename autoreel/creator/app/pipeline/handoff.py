"""HANDOFF stage: publish the finished package into ``ready_test/<job_id>/``.

Files: ``video.mp4``, ``thumbnail.jpg``, ``script.json`` and ``manifest.json``.
The manifest is validated by :class:`shared.schemas.Manifest` before it is
written, so the Tester/Publisher can trust the contract.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from shared.db.models import Job
from shared.handoff import READY_TEST, job_key, write_json, write_model
from shared.schemas import Brief, Manifest
from shared.schemas.common import ManifestStatus, Platform
from shared.storage import HandoffStorage

from app.channel import ChannelSettings
from app.pipeline.errors import CreatorStageError
from app.pipeline.models import ScriptPlan, Stage, VideoMetadata
from app.repository import ensure_utc

logger = logging.getLogger("creator.pipeline.handoff")


@dataclass(frozen=True, slots=True)
class HandoffFiles:
    video_key: str
    thumbnail_key: str
    script_key: str
    manifest_key: str
    manifest: Manifest


def choose_platform(channel: ChannelSettings) -> Platform:
    """First platform the channel targets, defaulting to YouTube."""
    for target in channel.platform_targets:
        try:
            return Platform(target)
        except ValueError:
            continue
    return Platform.YOUTUBE


def _scheduled_at(job: Job, brief: Brief) -> datetime:
    """Timezone-aware publish time: job override, brief deadline, or +1h."""
    candidate = job.scheduled_for or brief.deadline
    candidate = ensure_utc(candidate)
    now = datetime.now(timezone.utc)
    return candidate if candidate > now else now + timedelta(hours=1)


def build_manifest(
    job: Job,
    brief: Brief,
    metadata: VideoMetadata,
    channel: ChannelSettings,
) -> Manifest:
    """Assemble the publish contract from the finished package."""
    return Manifest(
        job_id=job.id,
        channel_id=channel.channel_id,
        platform=choose_platform(channel),
        format=brief.format,
        title=metadata.title[:100],
        description=metadata.description,
        hashtags=metadata.hashtags,
        scheduled_at=_scheduled_at(job, brief),
        ai_disclosure=True,
        risk_notes=brief.risk_notes,
        status=ManifestStatus.DRAFT,
    )


def write_handoff(
    storage: HandoffStorage,
    job: Job,
    brief: Brief,
    channel: ChannelSettings,
    script: ScriptPlan,
    metadata: VideoMetadata,
    video_path: Path,
    thumbnail_path: Path,
) -> HandoffFiles:
    """Copy the package into storage and write the validated manifest."""
    for path, label in ((video_path, "video"), (thumbnail_path, "thumbnail")):
        if not path.is_file():
            raise CreatorStageError(Stage.HANDOFF, f"missing {label} artifact: {path}")

    video_key = job_key(READY_TEST, job.id, "video.mp4")
    thumbnail_key = job_key(READY_TEST, job.id, "thumbnail.jpg")
    script_key = job_key(READY_TEST, job.id, "script.json")
    manifest_key = job_key(READY_TEST, job.id, "manifest.json")

    storage.write_bytes(video_key, video_path.read_bytes())
    storage.write_bytes(thumbnail_key, thumbnail_path.read_bytes())
    write_json(storage, script_key, script.model_dump(mode="json"))

    manifest = build_manifest(job, brief, metadata, channel)
    write_model(storage, manifest_key, manifest)

    logger.info(
        "handoff_written",
        extra={
            "job_id": str(job.id),
            "manifest_key": manifest_key,
            "platform": manifest.platform.value,
            "format": manifest.format.value,
        },
    )
    return HandoffFiles(
        video_key=video_key,
        thumbnail_key=thumbnail_key,
        script_key=script_key,
        manifest_key=manifest_key,
        manifest=manifest,
    )
