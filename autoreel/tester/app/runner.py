"""One test run: load the handoff, execute the checks, build the report, decide."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.orm import Session

import app.checks  # noqa: F401  (registers all eight checks)
from app.config import TesterSettings
from app.context import CheckContext
from app.decide import Decision, apply_decision
from app.registry import run_checks
from shared.db.models import Channel, Job, TestReportRecord
from shared.handoff import READY_TEST, brief_key, job_key, read_json, read_model
from shared.providers.base import LLMProvider, ProviderCapability
from shared.providers.factory import resolve_agent_providers
from shared.schemas import (
    Brief,
    CheckName,
    Manifest,
    TestCheck,
    TestReport,
    Verdict,
    worst_verdict,
)
from shared.storage import HandoffStorage

logger = logging.getLogger(__name__)

SCRIPT_FILE = "script.json"
VIDEO_FILE = "video.mp4"
THUMBNAIL_FILE = "thumbnail.jpg"


class JobNotFound(LookupError):
    """No job row for the requested id."""


class HandoffNotFound(LookupError):
    """The Creator handoff (manifest) is missing from ``ready_test/``."""


@dataclass(frozen=True)
class TestRunResult:
    """Everything the API and worker need to report one run."""

    job_id: UUID
    report: TestReport
    decision: Decision
    brief: Brief | None = None


def load_manifest(storage: HandoffStorage, job_id: UUID) -> Manifest:
    """Read and validate ``ready_test/<job_id>/manifest.json``."""
    key = job_key(READY_TEST, job_id, "manifest.json")
    if not storage.exists(key):
        raise HandoffNotFound(f"manifest not found at {key}")
    return read_model(storage, key, Manifest)


def load_script(storage: HandoffStorage, job_id: UUID) -> dict:
    """Read ``script.json``; a missing script yields an empty dict."""
    key = job_key(READY_TEST, job_id, SCRIPT_FILE)
    if not storage.exists(key):
        return {}
    return read_json(storage, key)


def load_brief(storage: HandoffStorage, job: Job, script: dict) -> Brief | None:
    """Best-effort brief lookup from ``briefs/<brief_id>.json``."""
    candidates: list[object] = []
    if job.brief_id is not None:
        candidates.append(job.brief_id)
    if isinstance(script, dict):
        candidates.append(script.get("brief_id"))
    payload = job.payload if isinstance(job.payload, dict) else {}
    candidates.append(payload.get("brief_id"))

    seen: set[str] = set()
    for candidate in candidates:
        if not candidate:
            continue
        key = brief_key(candidate)
        if key in seen:
            continue
        seen.add(key)
        if not storage.exists(key):
            continue
        try:
            return read_model(storage, key, Brief)
        except Exception as exc:  # invalid brief must not crash the run
            logger.warning("invalid_brief", extra={"key": key, "error": str(exc)})
    return None


def build_report(job_id: UUID, checks: list[TestCheck]) -> TestReport:
    """Aggregate checks into the strict handoff contract."""
    overall = worst_verdict(check.verdict for check in checks)
    fix_instructions: list[str] = []
    for check in checks:
        if check.verdict is Verdict.PASS:
            continue
        reasons = check.reasons or [f"{check.name.value} check did not pass"]
        fix_instructions.extend(f"[{check.name.value}] {reason}" for reason in reasons)
    if overall is Verdict.FAIL and not fix_instructions:
        fix_instructions.append("Review the failing checks and regenerate the video.")
    return TestReport(
        job_id=job_id,
        checks=checks,
        overall=overall,
        fix_instructions=fix_instructions[:20],
    )


def run_test_job(
    db: Session,
    storage: HandoffStorage,
    job_id: UUID,
    *,
    settings: TesterSettings | None = None,
    llm: LLMProvider | None = None,
    only: Iterable[CheckName] | None = None,
    now: datetime | None = None,
    actor: str = "tester",
) -> TestRunResult:
    """Run the full gate for one job and persist the outcome.

    Raises:
        JobNotFound: No such job.
        HandoffNotFound: The ``ready_test`` manifest is missing/invalid.
    """
    job = db.get(Job, job_id)
    if job is None:
        raise JobNotFound(f"Job {job_id} not found")
    if llm is None:
        primary_llm = resolve_agent_providers(
            db, agent="tester", capability=ProviderCapability.LLM
        ).primary
        if isinstance(primary_llm, LLMProvider):
            llm = primary_llm
    manifest = load_manifest(storage, job_id)
    script = load_script(storage, job_id)
    brief = load_brief(storage, job, script)
    channel = db.get(Channel, manifest.channel_id)

    ctx = CheckContext(
        job_id=job_id,
        manifest=manifest,
        script=script,
        storage=storage,
        now=now or datetime.now(timezone.utc),
        brief=brief,
        job=job,
        channel=channel,
        settings=settings or TesterSettings(),
        db=db,
        llm=llm,
        video_key=job_key(READY_TEST, job_id, VIDEO_FILE),
        thumbnail_key=job_key(READY_TEST, job_id, THUMBNAIL_FILE),
    )
    checks = run_checks(ctx, only=only)
    report = build_report(job_id, checks)

    db.add(
        TestReportRecord(
            job_id=job_id,
            checks=[check.model_dump(mode="json") for check in report.checks],
            overall=report.overall,
            fix_instructions=report.fix_instructions,
        )
    )
    db.flush()

    decision = apply_decision(
        db,
        storage,
        job=job,
        manifest=manifest,
        report=report,
        brief=brief,
        settings=ctx.settings,
        actor=actor,
    )
    logger.info(
        "test_run_completed",
        extra={
            "job_id": str(job_id),
            "overall": report.overall.value,
            "decision": decision.outcome,
            "job_status": decision.job_status.value,
            "checks": {check.name.value: check.verdict.value for check in report.checks},
        },
    )
    return TestRunResult(job_id=job_id, report=report, decision=decision, brief=brief)
