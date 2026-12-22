"""Database engine and request-scoped session dependency.

Same pattern as the orchestrator: the engine is built once from
``DATABASE_URL``; tests override :func:`get_db` with an in-memory SQLite
session factory.
"""

from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy.orm import Session

from shared.config import get_settings
from shared.db.session import make_engine, make_session_factory

_settings = get_settings()
engine = make_engine(_settings.database_url)
SessionLocal = make_session_factory(engine)


def get_db() -> Iterator[Session]:
    """Yield a session and always close it (no implicit commit)."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
