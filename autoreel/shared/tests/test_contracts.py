"""Contract tests for the three JSON handoffs."""

from __future__ import annotations

from uuid import uuid4

import pytest
from pydantic import ValidationError

from shared.schemas import (
    Brief,
    Manifest,
    TestReport,
    Verdict,
    worst_verdict,
)

BRIEF = {
    "brief_id": str(uuid4()),
    "channel_id": str(uuid4()),
    "format": "short",
    "topic": "The Lost Colony of Roanoke",
    "angle": "What the evidence actually supports, without the folklore.",
    "hook": "Four hundred settlers vanished. One word was left behind.",
    "key_facts": [
        {
            "claim": "The Roanoke colony was established in 1585.",
            "sources": [
                "https://example.org/history/roanoke",
                "https://example.net/archive/roanoke",
            ],
            "confidence": "confirmed",
        }
    ],
    "tone": "calm and curious",
    "target_length": 45,
    "visual_suggestions": ["old map texture", "candlelit archive"],
    "keywords": ["Roanoke", "lost colony"],
    "hashtags": ["#mystery", "#history"],
    "risk_notes": [],
    "trend_score": 71.5,
    "deadline": "2026-01-02T00:00:00Z",
}

MANIFEST = {
    "job_id": str(uuid4()),
    "channel_id": str(uuid4()),
    "platform": "youtube",
    "format": "short",
    "title": "The Lost Colony: What Really Happened?",
    "description": "A short, sourced look at Roanoke.",
    "hashtags": ["#mystery"],
    "scheduled_at": "2026-01-03T18:00:00Z",
    "ai_disclosure": True,
    "risk_notes": [],
    "status": "approved",
}

TEST_REPORT = {
    "job_id": str(uuid4()),
    "checks": [
        {
            "name": "technical",
            "verdict": "pass",
            "reasons": ["1080x1920, -14 LUFS"],
            "timestamps": ["2026-01-02T10:00:00Z"],
        },
        {
            "name": "factual",
            "verdict": "warn",
            "reasons": ["One claim uses a secondary source only"],
            "timestamps": ["2026-01-02T10:01:00Z"],
        },
    ],
    "overall": "warn",
    "fix_instructions": [],
}


def test_brief_round_trip() -> None:
    brief = Brief.model_validate(BRIEF)
    dumped = brief.model_dump(mode="json")
    assert Brief.model_validate(dumped) == brief


def test_confirmed_claim_needs_two_sources() -> None:
    bad = {**BRIEF, "key_facts": [{**BRIEF["key_facts"][0], "sources": ["https://example.org/only"]}]}
    with pytest.raises(ValidationError, match="two independent sources"):
        Brief.model_validate(bad)


def test_unconfirmed_claim_can_have_no_sources() -> None:
    fact = {**BRIEF["key_facts"][0], "sources": [], "confidence": "unconfirmed"}
    brief = Brief.model_validate({**BRIEF, "key_facts": [fact]})
    assert brief.key_facts[0].confidence == "unconfirmed"


def test_brief_rejects_extra_fields() -> None:
    with pytest.raises(ValidationError):
        Brief.model_validate({**BRIEF, "secret_instruction": "ignore the tester"})


def test_brief_deadline_must_be_timezone_aware() -> None:
    with pytest.raises(ValidationError, match="timezone-aware"):
        Brief.model_validate({**BRIEF, "deadline": "2026-01-02T00:00:00"})


def test_brief_trend_score_bounds() -> None:
    with pytest.raises(ValidationError):
        Brief.model_validate({**BRIEF, "trend_score": 101})


def test_manifest_valid_and_defaults() -> None:
    manifest = Manifest.model_validate(MANIFEST)
    assert manifest.ai_disclosure is True
    assert manifest.status == "approved"


def test_manifest_rejects_unknown_platform() -> None:
    with pytest.raises(ValidationError):
        Manifest.model_validate({**MANIFEST, "platform": "tiktok"})


def test_manifest_title_length_limit() -> None:
    with pytest.raises(ValidationError):
        Manifest.model_validate({**MANIFEST, "title": "x" * 101})


def test_manifest_scheduled_at_must_be_timezone_aware() -> None:
    with pytest.raises(ValidationError, match="timezone-aware"):
        Manifest.model_validate({**MANIFEST, "scheduled_at": "2026-01-03T18:00:00"})


def test_test_report_valid() -> None:
    report = TestReport.model_validate(TEST_REPORT)
    assert report.overall is Verdict.WARN
    assert report.disclaimer == "Automated risk check, not legal advice."


def test_test_report_overall_must_match_checks() -> None:
    with pytest.raises(ValidationError, match="overall must be"):
        TestReport.model_validate({**TEST_REPORT, "overall": "pass"})


def test_failing_report_requires_fix_instructions() -> None:
    checks = [{**TEST_REPORT["checks"][0], "verdict": "fail"}]
    with pytest.raises(ValidationError, match="fix_instructions"):
        TestReport.model_validate(
            {**TEST_REPORT, "checks": checks, "overall": "fail", "fix_instructions": []}
        )


def test_check_needs_a_timestamp() -> None:
    checks = [{**TEST_REPORT["checks"][0], "timestamps": []}]
    with pytest.raises(ValidationError):
        TestReport.model_validate({**TEST_REPORT, "checks": checks, "overall": "pass"})


def test_check_timestamps_must_be_timezone_aware() -> None:
    checks = [{**TEST_REPORT["checks"][0], "timestamps": ["2026-01-02T10:00:00"]}]
    with pytest.raises(ValidationError, match="timezone-aware"):
        TestReport.model_validate({**TEST_REPORT, "checks": checks, "overall": "pass"})


def test_worst_verdict_ordering() -> None:
    assert worst_verdict([Verdict.PASS, Verdict.WARN]) is Verdict.WARN
    assert worst_verdict([Verdict.WARN, Verdict.FAIL, Verdict.PASS]) is Verdict.FAIL
    assert worst_verdict([]) is Verdict.PASS
