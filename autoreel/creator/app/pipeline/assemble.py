"""ASSEMBLE stage: mux scene visuals + audio into the final video.

``MockAssembler`` writes a small placeholder MP4 container description and is
what tests use. ``FFmpegAssembler`` shells out to FFmpeg -- only when the binary
is actually on PATH -- and raises :class:`AssemblerUnavailable` otherwise. No
Python media library is required.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from shared.schemas.common import VideoFormat

from app.config import CreatorSettings
from app.pipeline.errors import AssemblerUnavailable, CreatorError

logger = logging.getLogger("creator.pipeline.assemble")

_DIMENSIONS = {
    "9:16": (1080, 1920),
    "16:9": (1920, 1080),
}


@dataclass(frozen=True, slots=True)
class SceneMedia:
    """Everything the assembler needs for one scene."""

    scene_index: int
    visual_path: Path
    visual_kind: str  # "video" | "image"
    audio_path: Path
    duration: float


@dataclass(frozen=True, slots=True)
class AssemblyInput:
    scenes: tuple[SceneMedia, ...]
    captions_path: Path | None
    aspect_ratio: str
    format: VideoFormat


class Assembler(Protocol):
    """Renders an :class:`AssemblyInput` into a video file."""

    name: str

    def assemble(self, assembly: AssemblyInput, out_path: Path) -> Path: ...


class MockAssembler:
    """Deterministic placeholder; never touches FFmpeg or the network."""

    name = "mock"

    def assemble(self, assembly: AssemblyInput, out_path: Path) -> Path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "assembler": self.name,
            "format": assembly.format.value,
            "aspect_ratio": assembly.aspect_ratio,
            "duration_seconds": round(sum(scene.duration for scene in assembly.scenes), 2),
            "scenes": [
                {
                    "scene": scene.scene_index,
                    "visual": Path(scene.visual_path).name,
                    "kind": scene.visual_kind,
                    "audio": Path(scene.audio_path).name,
                    "duration": scene.duration,
                }
                for scene in assembly.scenes
            ],
        }
        out_path.write_bytes(
            b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom\n"
            + json.dumps(payload, sort_keys=True).encode("utf-8")
        )
        return out_path


class FFmpegAssembler:
    """Real assembly through the FFmpeg CLI (subprocess only)."""

    name = "ffmpeg"

    def __init__(self, ffmpeg_bin: str | None = None) -> None:
        self.ffmpeg_bin = ffmpeg_bin or shutil.which("ffmpeg")

    @property
    def available(self) -> bool:
        return bool(self.ffmpeg_bin)

    def assemble(self, assembly: AssemblyInput, out_path: Path) -> Path:
        if not self.ffmpeg_bin:
            raise AssemblerUnavailable("ffmpeg is not installed or not on PATH")
        if not assembly.scenes:
            raise AssemblerUnavailable("nothing to assemble")

        width, height = _DIMENSIONS.get(assembly.aspect_ratio, _DIMENSIONS["9:16"])
        command: list[str] = [self.ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error"]
        filters: list[str] = []
        scene_count = len(assembly.scenes)

        for index, scene in enumerate(assembly.scenes):
            if scene.visual_kind == "image":
                command += [
                    "-loop", "1", "-t", f"{scene.duration:.3f}", "-i", str(scene.visual_path)
                ]
            else:
                command += ["-t", f"{scene.duration:.3f}", "-i", str(scene.visual_path)]
        for scene in assembly.scenes:
            command += ["-i", str(scene.audio_path)]

        for index in range(scene_count):
            filters.append(
                f"[{index}:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30[v{index}]"
            )
        concat_video = "".join(f"[v{index}]" for index in range(scene_count))
        filters.append(f"{concat_video}concat=n={scene_count}:v=1:a=0[vout]")

        # Trim/pad each narration to its scene length so audio and video stay in sync.
        for index, scene in enumerate(assembly.scenes):
            filters.append(
                f"[{scene_count + index}:a]atrim=0:{scene.duration:.3f},"
                f"apad=whole_dur={scene.duration:.3f},asetpts=PTS-STARTPTS[aud{index}]"
            )
        audio_labels = "".join(f"[aud{index}]" for index in range(scene_count))
        filters.append(f"{audio_labels}concat=n={scene_count}:v=0:a=1[aout]")

        video_label = "vout"
        if assembly.captions_path and assembly.captions_path.is_file():
            escaped = _escape_filter_path(assembly.captions_path)
            filters.append(f"[vout]subtitles='{escaped}'[vsub]")
            video_label = "vsub"

        command += [
            "-filter_complex",
            ";".join(filters),
            "-map",
            f"[{video_label}]",
            "-map",
            "[aout]",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(out_path),
        ]

        out_path.parent.mkdir(parents=True, exist_ok=True)
        logger.info("ffmpeg_assemble", extra={"scenes": scene_count, "output": out_path.name})
        try:
            subprocess.run(command, check=True, capture_output=True, text=True, timeout=900)
        except subprocess.CalledProcessError as exc:
            stderr = (exc.stderr or "")[-800:]
            raise CreatorError(f"ffmpeg failed: {stderr}") from exc
        return out_path


def _escape_filter_path(path: Path) -> str:
    """Escape a Windows/POSIX path for use inside an FFmpeg filter argument."""
    value = str(path.resolve()).replace("\\", "/")
    value = value.replace(":", "\\:").replace("'", "\\'")
    return value


def build_assembler(settings: CreatorSettings) -> Assembler:
    """Select FFmpeg when available (or forced), mock otherwise."""
    choice = settings.assembler.lower()
    if choice == "mock":
        return MockAssembler()
    ffmpeg = FFmpegAssembler()
    if choice == "ffmpeg":
        return ffmpeg
    return ffmpeg if ffmpeg.available else MockAssembler()
