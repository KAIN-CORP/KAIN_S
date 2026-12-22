"""CAPTIONS stage: word-level captions with an optional Whisper adapter.

Whisper is imported lazily. When it is not installed -- or transcription fails
for any reason -- deterministic word timings derived from the narration and the
audio duration are used instead, so the pipeline never depends on a heavy
optional dependency.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Protocol

from app.config import CreatorSettings
from app.pipeline.errors import CaptionerUnavailable
from app.pipeline.models import (
    CaptionsBundle,
    SceneAudio,
    SceneCaptions,
    ScriptPlan,
    WordTiming,
)

logger = logging.getLogger("creator.pipeline.captions")


class Captioner(Protocol):
    """Produces word timings for one scene."""

    name: str

    def captions_for(
        self, scene_index: int, narration: str, audio_path: str, duration: float
    ) -> SceneCaptions: ...


class MockCaptioner:
    """Evenly distributes the narration words across the scene duration."""

    name = "mock"

    def captions_for(
        self, scene_index: int, narration: str, audio_path: str, duration: float
    ) -> SceneCaptions:
        words = narration.split()
        if not words:
            return SceneCaptions(scene_index=scene_index, words=[])
        per_word = max(0.05, duration / len(words))
        timings: list[WordTiming] = []
        for index, word in enumerate(words):
            start = round(index * per_word, 3)
            end = round(min(duration, (index + 1) * per_word), 3)
            timings.append(WordTiming(word=word, start=start, end=end))
        return SceneCaptions(scene_index=scene_index, words=timings)


class WhisperCaptioner:
    """Lazy Whisper adapter. Import and model load happen on first use."""

    name = "whisper"

    def __init__(self, model_size: str = "base") -> None:
        self.model_size = model_size
        self._model: object | None = None

    def _load_model(self) -> object:
        if self._model is not None:
            return self._model
        try:
            import whisper  # type: ignore[import-not-found]  # optional dependency
        except ImportError as exc:  # pragma: no cover - whisper not installed in CI
            raise CaptionerUnavailable("whisper is not installed") from exc
        self._model = whisper.load_model(self.model_size)
        return self._model

    def captions_for(
        self, scene_index: int, narration: str, audio_path: str, duration: float
    ) -> SceneCaptions:  # pragma: no cover - requires the optional dependency
        model = self._load_model()
        result = model.transcribe(audio_path, word_timestamps=True)  # type: ignore[attr-defined]
        words: list[WordTiming] = []
        for segment in result.get("segments", []):
            for item in segment.get("words", []):
                word = str(item.get("word", "")).strip()
                if not word:
                    continue
                words.append(
                    WordTiming(
                        word=word,
                        start=round(float(item.get("start", 0.0)), 3),
                        end=round(float(item.get("end", 0.0)), 3),
                    )
                )
        if not words:
            return MockCaptioner().captions_for(scene_index, narration, audio_path, duration)
        return SceneCaptions(scene_index=scene_index, words=words)


def build_captioner(settings: CreatorSettings) -> Captioner:
    """Select Whisper or the deterministic mock from configuration."""
    choice = settings.captions.lower()
    if choice == "mock":
        return MockCaptioner()
    if choice == "whisper":
        return WhisperCaptioner(settings.whisper_model)
    # auto: only use Whisper when the package can actually be imported.
    import importlib.util

    if importlib.util.find_spec("whisper") is not None:
        return WhisperCaptioner(settings.whisper_model)
    return MockCaptioner()


def generate_captions(
    script: ScriptPlan,
    audio: list[SceneAudio],
    captioner: Captioner,
    out_dir: Path,
) -> CaptionsBundle:
    """Transcribe every scene, falling back to mock timings on failure."""
    out_dir.mkdir(parents=True, exist_ok=True)
    audio_by_scene = {item.scene_index: item for item in audio}
    fallback = MockCaptioner()
    scenes: list[SceneCaptions] = []
    used = captioner.name

    for scene in script.scenes:
        scene_audio = audio_by_scene.get(scene.index)
        duration = scene_audio.duration_seconds if scene_audio else scene.duration_seconds
        audio_path = scene_audio.path if scene_audio else ""
        try:
            captions = captioner.captions_for(
                scene.index, scene.narration, audio_path, duration
            )
        except Exception as exc:  # optional adapter failure must not kill the run
            logger.warning(
                "captions_fallback",
                extra={"scene": scene.index, "captioner": captioner.name, "error": type(exc).__name__},
            )
            captions = fallback.captions_for(
                scene.index, scene.narration, audio_path, duration
            )
            used = "mock"
        scenes.append(captions)

    bundle = CaptionsBundle(scenes=scenes, source=used)
    write_srt(bundle, out_dir / "captions.srt")
    return bundle


def _srt_timestamp(seconds: float) -> str:
    milliseconds = int(round(seconds * 1000))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def write_srt(bundle: CaptionsBundle, path: Path, words_per_cue: int = 8) -> Path:
    """Write a simple SRT from word timings (for burn-in or review)."""
    cues: list[str] = []
    counter = 1
    offset = 0.0
    for scene in bundle.scenes:
        words = scene.words
        for start_index in range(0, len(words), words_per_cue):
            chunk = words[start_index : start_index + words_per_cue]
            if not chunk:
                continue
            start = offset + chunk[0].start
            end = offset + chunk[-1].end
            text = " ".join(word.word for word in chunk)
            cues.append(
                f"{counter}\n{_srt_timestamp(start)} --> {_srt_timestamp(end)}\n{text}\n"
            )
            counter += 1
        if words:
            offset += words[-1].end
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(cues), encoding="utf-8")
    return path
