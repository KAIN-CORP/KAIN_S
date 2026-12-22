"""``test_report.json`` -- the Tester's verdict on a created video."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Literal
from uuid import UUID

from pydantic import Field, model_validator

from shared.schemas.common import CheckName, ContractModel, Verdict, worst_verdict

DISCLAIMER = "Automated risk check, not legal advice."


class TestCheck(ContractModel):
    """One named check with its evidence trail."""

    name: CheckName
    verdict: Verdict
    reasons: list[str] = Field(default_factory=list)
    timestamps: list[datetime] = Field(min_length=1)

    @model_validator(mode="after")
    def _timestamps_must_be_timezone_aware(self) -> "TestCheck":
        if any(ts.tzinfo is None for ts in self.timestamps):
            raise ValueError("timestamps must be timezone-aware (UTC)")
        return self


class TestReport(ContractModel):
    """Aggregated QA/compliance report for one job.

    ``overall`` must equal the most severe check verdict. A failing report must
    tell the Creator what to fix. Every report is labelled as an automated risk
    check, not legal advice.
    """

    #: Prevent pytest from trying to collect this model as a test class.
    __test__: ClassVar[bool] = False

    job_id: UUID
    checks: list[TestCheck] = Field(min_length=1)
    overall: Verdict
    fix_instructions: list[str] = Field(default_factory=list)
    disclaimer: Literal["Automated risk check, not legal advice."] = DISCLAIMER

    @model_validator(mode="after")
    def _overall_must_match_checks(self) -> "TestReport":
        expected = worst_verdict(check.verdict for check in self.checks)
        if self.overall is not expected:
            raise ValueError(f"overall must be the worst check verdict ({expected})")
        if self.overall is Verdict.FAIL and not self.fix_instructions:
            raise ValueError("A failing report requires fix_instructions")
        return self
