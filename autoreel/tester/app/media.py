"""Optional ffprobe media inspection.

ffprobe is a nice-to-have: containers and CI may not ship ffmpeg, and the test
suite uses small text placeholders. When probing is unavailable or the file is
not real media, checks fall back to existence/size/extension hints instead of
failing the job.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class MediaProbe:
    """The subset of ffprobe output the technical check cares about."""

    duration_seconds: float
    width: int | None
    height: int | None
    has_video: bool
    has_audio: bool


def ffprobe_available() -> bool:
    """True when an ffprobe binary is on PATH."""
    return shutil.which("ffprobe") is not None


def probe_media(path: Path, *, timeout: float = 15.0) -> MediaProbe | None:
    """Probe a local media file, or return None when that is not possible."""
    if not ffprobe_available() or not path.is_file():
        return None
    command = [
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    try:
        payload = json.loads(completed.stdout or "{}")
        streams = payload.get("streams") or []
        video = next((s for s in streams if s.get("codec_type") == "video"), None)
        duration = float((payload.get("format") or {}).get("duration") or 0.0)
        width = int(video["width"]) if video and video.get("width") else None
        height = int(video["height"]) if video and video.get("height") else None
        return MediaProbe(
            duration_seconds=duration,
            width=width,
            height=height,
            has_video=video is not None,
            has_audio=any(s.get("codec_type") == "audio" for s in streams),
        )
    except (ValueError, TypeError, json.JSONDecodeError):
        return None
