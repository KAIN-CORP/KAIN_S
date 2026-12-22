"""VOICE stage: text-to-speech per scene with the channel's voice."""

from __future__ import annotations

import logging
from pathlib import Path

from shared.providers.base import TTSProvider

from app.channel import ChannelSettings
from app.pipeline.async_utils import run_async
from app.pipeline.models import SceneAudio, ScriptPlan

logger = logging.getLogger("creator.pipeline.voice")

#: Mock TTS writes text; real providers use the extension to pick a format.
AUDIO_SUFFIX = ".mp3"


def synthesize_scenes(
    script: ScriptPlan,
    tts: TTSProvider,
    channel: ChannelSettings,
    out_dir: Path,
) -> list[SceneAudio]:
    """Render every scene's narration and return the audio manifest."""
    out_dir.mkdir(parents=True, exist_ok=True)
    voice = channel.voice_id
    results: list[SceneAudio] = []

    for scene in script.scenes:
        out_path = out_dir / f"scene_{scene.index:03d}{AUDIO_SUFFIX}"
        audio = run_async(
            tts.synthesize(scene.narration, voice=voice, out_path=str(out_path))
        )
        results.append(
            SceneAudio(
                scene_index=scene.index,
                path=audio.path,
                duration_seconds=audio.duration_seconds,
                voice=audio.voice,
            )
        )
        logger.info(
            "voice_scene_synthesized",
            extra={
                "scene": scene.index,
                "provider": getattr(tts, "name", "unknown"),
                "duration_seconds": round(audio.duration_seconds, 2),
            },
        )

    return results
