"""FastAPI dependencies shared by the Creator routers."""

from __future__ import annotations

from shared.config import get_settings
from shared.storage import HandoffStorage, build_storage

from app.config import CreatorSettings, get_creator_settings


def get_handoff_storage() -> HandoffStorage:
    """Handoff storage selected from configuration (local dir or S3)."""
    return build_storage(get_settings())


def get_creator_config() -> CreatorSettings:
    """Creator pipeline settings (overridable in tests)."""
    return get_creator_settings()
