"""All eight checks, registered on import.

Importing :mod:`app.checks` is enough to populate the registry; ``runner`` does
it once at module import.
"""

from __future__ import annotations

from app.checks import (  # noqa: F401  (imported for registration side effects)
    ai_disclosure,
    copyright,
    factual,
    legal_defamation,
    metadata,
    originality,
    platform_policy,
    technical,
)
