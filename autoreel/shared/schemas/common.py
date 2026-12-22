"""Enums and base class shared by the handoff contracts."""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class ContractModel(BaseModel):
    """Strict base for every handoff payload."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class VideoFormat(StrEnum):
    SHORT = "short"
    LONG = "long"


class Platform(StrEnum):
    YOUTUBE = "youtube"
    INSTAGRAM = "instagram"


class ClaimConfidence(StrEnum):
    CONFIRMED = "confirmed"
    UNCONFIRMED = "unconfirmed"


class Verdict(StrEnum):
    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"


_VerdictRank = {Verdict.PASS: 0, Verdict.WARN: 1, Verdict.FAIL: 2}


def worst_verdict(verdicts: Iterable[Verdict]) -> Verdict:
    """Combine several verdicts into the most severe one (fail > warn > pass)."""
    worst = Verdict.PASS
    for verdict in verdicts:
        if _VerdictRank[Verdict(verdict)] > _VerdictRank[worst]:
            worst = Verdict(verdict)
    return worst


class CheckName(StrEnum):
    """The eight mandatory pre-publish checks."""

    TECHNICAL = "technical"
    FACTUAL = "factual"
    COPYRIGHT = "copyright"
    LEGAL_DEFAMATION = "legal_defamation"
    PLATFORM_POLICY = "platform_policy"
    AI_DISCLOSURE = "ai_disclosure"
    METADATA = "metadata"
    ORIGINALITY = "originality"


class ManifestStatus(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"
    PUBLISHING = "publishing"
    PUBLISHED = "published"
    FAILED = "failed"
