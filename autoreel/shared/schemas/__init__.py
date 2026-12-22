"""JSON handoff contracts exchanged between agents through storage.

Each handoff is a strict Pydantic model:

- :class:`Brief` -- Gatherer -> Creator (``brief.json``)
- :class:`Manifest` -- Creator/Tester -> Publisher (``manifest.json``)
- :class:`TestReport` -- Tester -> Orchestrator/Creator (``test_report.json``)

Contracts forbid unknown fields (``extra="forbid"``) so a producer cannot add a
field a consumer silently ignores.
"""

from shared.schemas.brief import Brief, KeyFact
from shared.schemas.common import (
    CheckName,
    ClaimConfidence,
    ContractModel,
    ManifestStatus,
    Platform,
    Verdict,
    VideoFormat,
    worst_verdict,
)
from shared.schemas.manifest import Manifest
from shared.schemas.test_report import TestCheck, TestReport

__all__ = [
    "Brief",
    "CheckName",
    "ClaimConfidence",
    "ContractModel",
    "KeyFact",
    "Manifest",
    "ManifestStatus",
    "Platform",
    "TestCheck",
    "TestReport",
    "Verdict",
    "VideoFormat",
    "worst_verdict",
]
