"""Locate the video and thumbnail for a job in handoff storage."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from shared.handoff import READY, READY_TEST, job_key
from shared.storage import HandoffStorage

VIDEO_NAMES = ("video.mp4", "video.webm", "video.mov", "video.mkv")
THUMBNAIL_NAMES = ("thumbnail.jpg", "thumbnail.jpeg", "thumbnail.png", "thumbnail.webp")


class MediaNotFound(Exception):
    """No video file was handed off for this job."""


@dataclass(frozen=True, slots=True)
class MediaFiles:
    video_path: Path
    thumbnail_path: Path | None


def _first_local(storage: HandoffStorage, stage: str, job_id: UUID, names: tuple[str, ...]) -> Path | None:
    for name in names:
        key = job_key(stage, job_id, name)
        if storage.exists(key):
            local = storage.local_path(key)
            if local is not None:
                return local
    return None


def resolve_media(storage: HandoffStorage, job_id: UUID) -> MediaFiles:
    """Find the video (required) and thumbnail (optional) for a job.

    The Publisher prefers ``ready/<job_id>/`` (the publish handoff) and falls
    back to ``ready_test/<job_id>/`` (the QA output) so it also works when the
    orchestrator only copies the manifest into ``ready/``.
    """
    for stage in (READY, READY_TEST):
        video = _first_local(storage, stage, job_id, VIDEO_NAMES)
        if video is not None:
            thumbnail = _first_local(storage, stage, job_id, THUMBNAIL_NAMES)
            return MediaFiles(video_path=video, thumbnail_path=thumbnail)
    raise MediaNotFound(
        f"No video for job {job_id} under ready/ or ready_test/ "
        f"(looked for {', '.join(VIDEO_NAMES)})"
    )
