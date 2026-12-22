"""Shared contracts and primitives for every AutoReel service.

Import from the repository root (containers set ``PYTHONPATH=/app``; pytest sets
``pythonpath = . orchestrator``). Modules:

- :mod:`shared.state_machine` -- job lifecycle transitions
- :mod:`shared.schemas` -- JSON handoff contracts between agents
- :mod:`shared.db` -- SQLAlchemy models and session helpers
- :mod:`shared.auth` -- password hashing and JWT helpers
- :mod:`shared.crypto` -- AES-GCM helpers for the secrets vault
- :mod:`shared.providers` -- provider interfaces
"""

__version__ = "0.1.0"
