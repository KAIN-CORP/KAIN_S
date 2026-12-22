"""Creator-specific settings.

Everything shared with other services (database, Redis, handoff storage,
provider vault) lives in :mod:`shared.config`. These are the knobs only the
video-production pipeline needs.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class CreatorSettings(BaseSettings):
    """Runtime options for the Creator agent.

    ``assembler`` and ``captions`` use ``auto`` by default: FFmpeg is used when
    the binary is on PATH, Whisper when the package is importable, and the mock
    implementations otherwise. Tests set both to ``mock`` explicitly.
    """

    model_config = SettingsConfigDict(
        env_prefix="CREATOR_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    #: Root directory for intermediate artifacts, one subdirectory per job.
    work_dir: str = "./work"
    #: ``auto`` | ``ffmpeg`` | ``mock``
    assembler: str = "auto"
    #: ``auto`` | ``whisper`` | ``mock``
    captions: str = "auto"
    #: Whisper model size (only used when the whisper package is installed).
    whisper_model: str = "base"
    #: Celery retry budget for a failing stage.
    max_stage_retries: int = 3


@lru_cache
def get_creator_settings() -> CreatorSettings:
    """Process-wide Creator settings singleton."""
    return CreatorSettings()
