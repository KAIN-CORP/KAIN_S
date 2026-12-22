"""The generated report must always satisfy the strict TestReport contract."""

from __future__ import annotations

from app.runner import run_test_job
from shared.schemas import TestReport, Verdict, worst_verdict
from shared.schemas.test_report import DISCLAIMER
from tests.helpers import seed_ready_job


def test_all_pass_report_validates_as_contract(db, storage, channel) -> None:
    seeded = seed_ready_job(db, storage, channel)
    result = run_test_job(db, storage, seeded["job"].id)

    report = TestReport.model_validate(result.report.model_dump(mode="json"))
    assert report.overall is worst_verdict(check.verdict for check in report.checks)
    assert report.disclaimer == DISCLAIMER
    assert len(report.checks) == 8


def test_failing_report_has_fix_instructions(db, storage, channel) -> None:
    seeded = seed_ready_job(db, storage, channel, with_video=False)
    result = run_test_job(db, storage, seeded["job"].id)

    assert result.report.overall is Verdict.FAIL
    assert result.report.fix_instructions
    report = TestReport.model_validate(result.report.model_dump(mode="json"))
    assert any("[technical]" in instruction for instruction in report.fix_instructions)


def test_api_report_validates_as_contract(client, db, storage, channel) -> None:
    seeded = seed_ready_job(db, storage, channel)
    client.post(f"/api/v1/tests/{seeded['job'].id}/run?sync=true")
    response = client.get(f"/api/v1/tests/{seeded['job'].id}/report")
    assert response.status_code == 200
    report = TestReport.model_validate(response.json())
    assert report.disclaimer == DISCLAIMER
    assert report.overall is Verdict.PASS
