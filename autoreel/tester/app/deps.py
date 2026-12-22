"""FastAPI dependencies: handoff storage and tester settings.

Both are functions so tests can override them with ``dependency_overrides``
(temp-directory storage and custom thresholds).
"""

from __future__ import annotations

from app.config import TesterSettings
from shared.config import get_settings
from shared.storage import HandoffStorage, build_storage


def get_storage() -> HandoffStorage:
    """Handoff storage selected from shared settings (local dir or S3)."""
    return build_storage(get_settings())


def get_tester_settings() -> TesterSettings:
    """Tester thresholds/blocklists, optionally from the environment."""
    return TesterSettings.from_env()
