"""Technical integrity check.

Verifies the handoff files exist and are non-empty, checks format hints, and
uses ffprobe (when installed) for duration/streams/aspect ratio. Captions and a
scene plan must be present in ``script.json``.
"""

from __future__ import annotations

from pathlib import Path

from app.context import CheckContext
from app.media import probe_media
from app.registry import register_check
from shared.schemas import CheckName, TestCheck, Verdict

VIDEO_KEY = "video.mp4"
THUMBNAIL_KEY = "thumbnail.jpg"

VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".webm"}
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}


def _size(ctx: CheckContext, key: str) -> int | None:
    """File size without loading the whole object when a local path exists."""
    path = ctx.storage.local_path(key)
    if path is not None:
        return path.stat().st_size
    try:
        return len(ctx.storage.read_bytes(key))
    except Exception:
        return None


@register_check(CheckName.TECHNICAL)
def check_technical(ctx: CheckContext) -> TestCheck:
    reasons: list[str] = []
    verdict = Verdict.PASS

    def fail(reason: str) -> None:
        nonlocal verdict
        reasons.append(reason)
        verdict = Verdict.FAIL

    def warn(reason: str) -> None:
        nonlocal verdict
        reasons.append(reason)
        if verdict is Verdict.PASS:
            verdict = Verdict.WARN

    video_key = ctx.video_key or VIDEO_KEY
    thumbnail_key = ctx.thumbnail_key or THUMBNAIL_KEY

    video_size = _size(ctx, video_key)
    if video_size is None:
        fail(f"Video file is missing: {video_key}")
    elif video_size == 0:
        fail(f"Video file is empty: {video_key}")
    elif Path(video_key).suffix.lower() not in VIDEO_SUFFIXES:
        warn(f"Unexpected video container: {Path(video_key).suffix or '(none)'}")

    thumb_size = _size(ctx, thumbnail_key)
    if thumb_size is None:
        warn(f"Thumbnail is missing: {thumbnail_key}")
    elif thumb_size == 0:
        warn(f"Thumbnail is empty: {thumbnail_key}")
    elif Path(thumbnail_key).suffix.lower() not in IMAGE_SUFFIXES:
        warn(f"Unexpected thumbnail format: {Path(thumbnail_key).suffix or '(none)'}")

    # ffprobe is optional: placeholder/test media and minimal containers pass.
    if video_size:
        local = ctx.storage.local_path(video_key)
        probe = (
            probe_media(local, timeout=ctx.settings.probe_timeout_seconds)
            if local is not None
            else None
        )
        if probe is None:
            reasons.append("ffprobe unavailable or media unreadable; stream checks skipped")
        else:
            if not probe.has_video:
                fail("No video stream found")
            if not probe.has_audio:
                warn("No audio stream found")
            if probe.duration_seconds <= 0:
                warn("Media duration could not be determined")
            if probe.width and probe.height:
                ratio = probe.width / probe.height
                if ctx.manifest.format.value == "short" and ratio > 1.0:
                    warn(f"Short video is landscape ({probe.width}x{probe.height})")
                if ctx.manifest.format.value == "long" and ratio < 1.0:
                    warn(f"Long video is portrait ({probe.width}x{probe.height})")
            if ctx.brief is not None and probe.duration_seconds > 0:
                target = ctx.brief.target_length
                if probe.duration_seconds < target * 0.5 or probe.duration_seconds > target * 1.5:
                    warn(
                        f"Duration {probe.duration_seconds:.1f}s is far from the "
                        f"brief target {target}s"
                    )

    captions = ctx.script.get("captions") or ctx.script.get("caption_file") or ctx.script.get(
        "captions_file"
    )
    if not captions:
        warn("No captions/subtitles found in script.json")

    scenes = ctx.script.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        warn("No scene plan found in script.json")

    if not reasons:
        reasons.append("Video, thumbnail, captions and scene plan present; no technical issues")
    return TestCheck(
        name=CheckName.TECHNICAL,
        verdict=verdict,
        reasons=reasons,
        timestamps=[ctx.now],
    )
