"""Rejection remediation: regenerate only the parts the Tester flagged.

The Tester writes ``rejected/<job_id>/{test_report.json,fix_instructions.txt}``.
Each failing check maps to the earliest pipeline stage that can fix it, and the
stage's dependents are re-run too (a new script invalidates voice, visuals,
captions, assembly, metadata and handoff). Runs are idempotent: the digest of
the report + instructions is recorded and a repeated run for an already
CREATED job is a no-op.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from shared.db.models import Job
from shared.handoff import READY_TEST, REJECTED, job_key, read_model
from shared.schemas import TestReport
from shared.schemas.common import CheckName, Verdict
from shared.state_machine import JobState
from shared.storage import HandoffStorage

from app.channel import ChannelSettings
from app.config import CreatorSettings
from app.pipeline.assemble import Assembler
from app.pipeline.captions import Captioner
from app.pipeline.errors import RemediationError
from app.pipeline.files import read_json_file, write_json_file
from app.pipeline.models import STAGE_ORDER, ProductionResult, Stage
from app.pipeline.production import Production
from app.providers import ProviderSet
from app.repository import (
    latest_video,
    load_brief,
    load_channel,
    transition_job,
)

logger = logging.getLogger("creator.pipeline.remediation")

#: Earliest stage that can address a failing check.
CHECK_TO_STAGES: dict[CheckName, list[Stage]] = {
    CheckName.TECHNICAL: [Stage.ASSEMBLE],
    CheckName.FACTUAL: [Stage.SCRIPT],
    CheckName.METADATA: [Stage.METADATA],
    CheckName.COPYRIGHT: [Stage.VISUALS],
    CheckName.LEGAL_DEFAMATION: [Stage.SCRIPT],
    CheckName.PLATFORM_POLICY: [Stage.SCRIPT],
    CheckName.AI_DISCLOSURE: [Stage.METADATA],
    CheckName.ORIGINALITY: [Stage.SCRIPT],
}

#: Stages that become stale when an earlier stage changes.
STAGE_DEPENDENTS: dict[Stage, list[Stage]] = {
    Stage.SCRIPT: [
        Stage.VOICE,
        Stage.VISUALS,
        Stage.CAPTIONS,
        Stage.ASSEMBLE,
        Stage.METADATA,
        Stage.HANDOFF,
    ],
    Stage.VOICE: [Stage.CAPTIONS, Stage.ASSEMBLE, Stage.HANDOFF],
    Stage.VISUALS: [Stage.ASSEMBLE, Stage.HANDOFF],
    Stage.CAPTIONS: [Stage.ASSEMBLE, Stage.HANDOFF],
    Stage.ASSEMBLE: [Stage.HANDOFF],
    Stage.METADATA: [Stage.HANDOFF],
    Stage.HANDOFF: [],
}


@dataclass(frozen=True, slots=True)
class RemediationPlan:
    stages: tuple[Stage, ...]
    checks: tuple[str, ...]
    digest: str
    fix_text: str


def _closure(seed: set[Stage]) -> tuple[Stage, ...]:
    result = set(seed)
    stack = list(seed)
    while stack:
        stage = stack.pop()
        for dependent in STAGE_DEPENDENTS[stage]:
            if dependent not in result:
                result.add(dependent)
                stack.append(dependent)
    return tuple(stage for stage in STAGE_ORDER if stage in result)


def _keyword_stages(fix_text: str) -> set[Stage]:
    text = fix_text.lower()
    stages: set[Stage] = set()
    if any(word in text for word in ("metadata", "title", "thumbnail", "description", "hashtag")):
        stages.add(Stage.METADATA)
    if any(word in text for word in ("script", "fact", "claim", "narration", "accuracy")):
        stages.add(Stage.SCRIPT)
    if any(word in text for word in ("video", "audio", "technical", "caption", "subtitle", "assemble")):
        stages.add(Stage.ASSEMBLE)
    return stages


def build_remediation_plan(report: TestReport, fix_text: str) -> RemediationPlan:
    """Map failing checks to the minimal set of stages to re-run."""
    failing = [check for check in report.checks if check.verdict is not Verdict.PASS]
    seed: set[Stage] = set()
    for check in failing:
        seed.update(CHECK_TO_STAGES.get(check.name, []))

    if not seed:
        seed = _keyword_stages(fix_text)
    if not seed:
        # Nothing actionable: refresh the script and metadata rather than
        # resubmitting a byte-identical package.
        seed = {Stage.SCRIPT, Stage.METADATA}

    checks = tuple(check.name.value for check in failing)
    digest = hashlib.sha256(
        (report.model_dump_json() + "\n" + fix_text).encode("utf-8")
    ).hexdigest()
    return RemediationPlan(
        stages=_closure(seed),
        checks=checks,
        digest=digest,
        fix_text=fix_text,
    )


def read_rejection(storage: HandoffStorage, job: Job) -> tuple[TestReport, str]:
    """Load the Tester's report and fix instructions from storage."""
    report_key = job_key(REJECTED, job.id, "test_report.json")
    if not storage.exists(report_key):
        raise RemediationError(f"No test report at {report_key}")
    report = read_model(storage, report_key, TestReport)

    fix_key = job_key(REJECTED, job.id, "fix_instructions.txt")
    if storage.exists(fix_key):
        fix_text = storage.read_bytes(fix_key).decode("utf-8", errors="replace")
    else:
        fix_text = "\n".join(report.fix_instructions)
    return report, fix_text


def _marker_path(settings: CreatorSettings, job: Job) -> Path:
    return Path(settings.work_dir) / str(job.id) / "remediation.json"


def remediate_job(
    db: Session,
    job: Job,
    *,
    storage: HandoffStorage,
    settings: CreatorSettings,
    providers: ProviderSet | None = None,
    assembler: Assembler | None = None,
    captioner: Captioner | None = None,
) -> ProductionResult:
    """Regenerate failing parts of a rejected job and resubmit it."""
    report, fix_text = read_rejection(storage, job)
    plan = build_remediation_plan(report, fix_text)
    marker_path = _marker_path(settings, job)
    marker: dict[str, Any] | None = read_json_file(marker_path, default=None)
    state = JobState(job.status)

    if state is JobState.CREATED and marker and marker.get("digest") == plan.digest:
        video = latest_video(db, job.id)
        logger.info(
            "remediation_noop",
            extra={"job_id": str(job.id), "digest": plan.digest[:12]},
        )
        return ProductionResult(
            job_id=job.id,
            status=state,
            created=False,
            manifest_key=job_key(READY_TEST, job.id, "manifest.json"),
            video_id=video.id if video is not None else None,
            noop=True,
        )

    if state is JobState.REJECTED:
        _, changed = transition_job(
            db,
            job,
            JobState.CREATING,
            actor="creator",
            reason=f"remediating checks: {', '.join(plan.checks) or 'unspecified'}",
        )
        if changed:
            logger.info(
                "remediation_started",
                extra={"job_id": str(job.id), "checks": list(plan.checks)},
            )
    elif state not in (JobState.CREATING, JobState.CREATED):
        raise RemediationError(f"Job {job.id} is {state.value}, not rejected")

    brief = load_brief(storage, job)
    channel: ChannelSettings = load_channel(db, job.channel_id)
    production = Production(
        db=db,
        job=job,
        brief=brief,
        channel=channel,
        storage=storage,
        settings=settings,
        providers=providers,
        assembler=assembler,
        captioner=captioner,
    )

    reason = f"remediation:{','.join(plan.checks) or 'instructions'}"
    work_dir = Path(settings.work_dir) / str(job.id)
    if not (work_dir / "script.json").is_file():
        # No reusable work directory: rebuild from scratch.
        result = production.run(reason=f"{reason}:rebuild")
    else:
        result = production.run_stages(list(plan.stages), reason=reason)

    write_json_file(
        marker_path,
        {
            "digest": plan.digest,
            "stages": [stage.value for stage in plan.stages],
            "checks": list(plan.checks),
            "at": datetime.now(timezone.utc).isoformat(),
        },
    )
    logger.info(
        "remediation_completed",
        extra={
            "job_id": str(job.id),
            "stages": [stage.value for stage in plan.stages],
            "status": result.status.value,
        },
    )
    return result
