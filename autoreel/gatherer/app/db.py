"""Database engine and request-scoped session dependency.

The engine is created lazily so importing ``app.db`` (for dependency overrides
in tests) never opens a connection or requires the production driver.
"""

from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from shared.config import get_settings
from shared.db.session import make_engine, make_session_factory

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    """Return the process engine, creating it on first use."""
    global _engine
    if _engine is None:
        _engine = make_engine(get_settings().database_url)
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Return the process session factory, creating it on first use."""
    global _session_factory
    if _session_factory is None:
        _session_factory = make_session_factory(get_engine())
    return _session_factory


def reset_db_state() -> None:
    """Dispose the engine and forget the factory (used by tests/tools)."""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None


def get_db() -> Iterator[Session]:
    """Yield a session and always close it (no implicit commit)."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()
