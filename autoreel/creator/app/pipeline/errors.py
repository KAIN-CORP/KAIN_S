"""Pipeline exception hierarchy.

Celery tasks retry on :class:`CreatorStageError`, so any provider or media
failure is wrapped in one by :class:`~app.pipeline.production.Production`.
"""

from __future__ import annotations

from app.pipeline.models import Stage


class CreatorError(Exception):
    """Base class for expected Creator failures."""


class CreatorStageError(CreatorError):
    """A pipeline stage failed and may be retried."""

    def __init__(self, stage: Stage | str, message: str) -> None:
        self.stage = Stage(stage)
        super().__init__(f"{self.stage.value}: {message}")


class MissingArtifactError(CreatorStageError):
    """A stage was asked to run before its upstream artifact exists."""


class AssemblerUnavailable(CreatorError):
    """FFmpeg was requested but is not installed."""


class CaptionerUnavailable(CreatorError):
    """Whisper was requested but is not importable."""


class RemediationError(CreatorError):
    """The rejection handoff is missing or cannot be acted on."""
