"""Publish orchestration.

``publish_job`` is the only entry point used by the API and the Celery tasks.
It owns every guard and side effect around a browser flow:

1. load the job and the approved ``ready/<job_id>/manifest.json``,
2. refuse a second publish for the same job (job state + existing PublishLog),
3. enforce the daily cap and the minimum gap,
4. transition SCHEDULED -> PUBLISHING and open a PublishLog,
5. run the platform flow (one retry only when the final click was not reached),
6. on success: PublishLog PUBLISHED, published/ artifacts, PUBLISHING -> PUBLISHED,
7. on failure: failed/<job_id>/error.json + FAILED,
8. on CAPTCHA/2FA/login/unusual activity: keep PUBLISHING, alert the owner.

A dry run never transitions the job, never writes a PublishLog and never
touches the handoff storage: it only rehearses the flow and returns its steps.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from shared.db.models import (
    AuditLog,
    Channel,
    ConnectedAccount,
    Job,
    LoginStatus,
    PublishLog,
    PublishStatus,
)
from shared.handoff import FAILED, PUBLISHED, READY, job_key, read_model, write_json, write_model
from shared.schemas.common import ManifestStatus, Platform
from shared.schemas.manifest import Manifest
from shared.state_machine import JobState, apply_transition
from shared.storage import HandoffStorage

from app.alerts import Alert
from app.config import PublisherSettings, get_publisher_settings
from app.flows.common import FlowContext, FlowResult
from app.flows.instagram import run_instagram_reel
from app.flows.youtube import run_youtube_upload
from app.loop import HumanInterventionRequired
from app.media import resolve_media
from app.runtime import PublisherRuntime, build_runtime
from app.safety import SafetyError, check_rate_limits

logger = logging.getLogger(__name__)

FLOWS = {
    Platform.YOUTUBE: run_youtube_upload,
    Platform.INSTAGRAM: run_instagram_reel,
}

#: One initial attempt plus one retry, and only before the final click.
MAX_ATTEMPTS = 2


class PublishError(Exception):
    """Base class for refused publish requests."""


class JobNotFound(PublishError):
    """No job with that id."""


class ManifestNotFound(PublishError):
    """No manifest in ready/<job_id>/."""


class ManifestInvalid(PublishError):
    """The manifest is not approved, not due, or belongs to another job."""


class PublishOutcomeStatus(StrEnum):
    PUBLISHED = "published"
    DRY_RUN = "dry_run"
    SKIPPED = "skipped"
    DEFERRED = "deferred"
    FAILED = "failed"
    HUMAN_INTERVENTION_REQUIRED = "human_intervention_required"


@dataclass
class PublishOutcome:
    """Result of one ``publish_job`` call (never an exception for expected cases)."""

    status: PublishOutcomeStatus
    job_id: UUID
    detail: str = ""
    url: str | None = None
    publish_log_id: UUID | None = None
    steps: list[str] = field(default_factory=list)
    screenshots: list[str] = field(default_factory=list)
    attempts: int = 0

    def as_dict(self) -> dict:
        return {
            "job_id": str(self.job_id),
            "status": self.status.value,
            "detail": self.detail,
            "url": self.url,
            "publish_log_id": str(self.publish_log_id) if self.publish_log_id else None,
            "steps": self.steps,
            "screenshots": self.screenshots,
            "attempts": self.attempts,
        }


def _now() -> datetime:
    return datetime.now(timezone.utc)


# -- manifest / job helpers --------------------------------------------------
def load_manifest(storage: HandoffStorage, job_id: UUID) -> Manifest:
    key = job_key(READY, job_id, "manifest.json")
    if not storage.exists(key):
        raise ManifestNotFound(f"No manifest at {key}")
    return read_model(storage, key, Manifest)


def validate_manifest(
    manifest: Manifest, job: Job, *, now: datetime, require_schedule: bool
) -> None:
    if manifest.job_id != job.id:
        raise ManifestInvalid(
            f"Manifest job_id {manifest.job_id} does not match job {job.id}"
        )
    if manifest.status is not ManifestStatus.APPROVED:
        raise ManifestInvalid(f"Manifest status is {manifest.status.value}, expected approved")
    if require_schedule and manifest.scheduled_at > now:
        raise ManifestInvalid(f"Manifest is scheduled for {manifest.scheduled_at.isoformat()}")


def check_idempotency(db: Session, job: Job) -> str | None:
    """Return why this job must not be published again, or None.

    Checks both the job state and the publish log, so a crash between the
    browser click and the DB update can never lead to a double post.
    """
    state = JobState(job.status)
    if state in {JobState.PUBLISHED, JobState.TRACKING}:
        return f"job is already {state.value}"
    logs = list(
        db.scalars(
            select(PublishLog)
            .where(PublishLog.job_id == job.id)
            .order_by(PublishLog.created_at)
        )
    )
    if any(log.status == PublishStatus.PUBLISHED for log in logs):
        return "a publish log already records a successful publish"
    if any(log.status == PublishStatus.STARTED for log in logs):
        return "a publish attempt is already in flight (or crashed mid-publish)"
    if state is JobState.PUBLISHING:
        return "job is PUBLISHING after a previous attempt; a human must review it"
    return None


def _account_row(db: Session, manifest: Manifest) -> ConnectedAccount | None:
    """The connected account that owns this channel/platform, if registered."""
    return db.scalar(
        select(ConnectedAccount).where(
            ConnectedAccount.platform == manifest.platform,
            ConnectedAccount.channel_id == manifest.channel_id,
        )
    )


def _account_for(db: Session, manifest: Manifest) -> str:
    account = _account_row(db, manifest)
    if account is not None and account.profile_ref:
        return _safe_account(account.profile_ref)
    return _safe_account(f"{manifest.platform.value}-{manifest.channel_id}")


#: Login states that require a human before a browser is even launched.
_BLOCKED_LOGIN_STATES = {LoginStatus.EXPIRED, LoginStatus.LOGGED_OUT, LoginStatus.CAPTCHA}


def _safe_account(value: str) -> str:
    cleaned = "".join(char if char.isalnum() or char in "-_." else "-" for char in value)
    return cleaned.strip(".-") or "default"


def _daily_cap(db: Session, manifest: Manifest, settings: PublisherSettings) -> int:
    channel = db.get(Channel, manifest.channel_id)
    cap = max(1, settings.daily_post_cap)
    if channel is not None and channel.daily_quota > 0:
        cap = min(cap, channel.daily_quota)
    return cap


# -- state transitions -------------------------------------------------------
def _transition(db: Session, job: Job, target: JobState, *, reason: str) -> bool:
    """Apply a validated transition + audit row. No-op when already there."""
    if JobState(job.status) is target:
        return False
    transition = apply_transition(
        JobState(job.status),
        target,
        retry_count=job.retry_count,
        actor="publisher",
        reason=reason,
    )
    job.status = transition.to_state
    db.add(
        AuditLog(
            actor="publisher",
            action="job.transition",
            entity_type="job",
            entity_id=str(job.id),
            details=transition.as_audit_details(),
        )
    )
    db.commit()
    db.refresh(job)
    return True


# -- artifacts ---------------------------------------------------------------
def _error_key(job_id: UUID) -> str:
    return job_key(FAILED, job_id, "error.json")


def _write_error(
    storage: HandoffStorage,
    job: Job,
    *,
    kind: str,
    message: str,
    attempts: int,
    screenshots: list[str],
    platform: Platform,
) -> None:
    write_json(
        storage,
        _error_key(job.id),
        {
            "job_id": str(job.id),
            "platform": platform.value,
            "kind": kind,
            "message": message,
            "attempts": attempts,
            "screenshots": screenshots,
            "at": _now().isoformat(),
        },
    )


def _write_success_artifacts(
    storage: HandoffStorage,
    job: Job,
    manifest: Manifest,
    publish_log: PublishLog,
    result: FlowResult,
    *,
    url: str,
    published_at: datetime,
    attempts: int,
) -> None:
    write_model(
        storage,
        job_key(PUBLISHED, job.id, "manifest.json"),
        manifest.model_copy(update={"status": ManifestStatus.PUBLISHED}),
    )
    write_json(
        storage,
        job_key(PUBLISHED, job.id, "publish_log.json"),
        {
            "job_id": str(job.id),
            "publish_log_id": str(publish_log.id),
            "platform": manifest.platform.value,
            "status": PublishStatus.PUBLISHED.value,
            "url": url,
            "published_at": published_at.isoformat(),
            "screenshots": list(publish_log.screenshots),
            "steps": result.steps,
            "attempts": attempts,
            "dry_run": False,
        },
    )
    storage.delete(_error_key(job.id))


# -- dispatch scanning -------------------------------------------------------
def find_due_jobs(
    db: Session,
    storage: HandoffStorage,
    *,
    now: datetime | None = None,
    limit: int = 25,
) -> list[UUID]:
    """Job ids whose ready/ manifest is approved, due and not yet published."""
    now = now or _now()
    due: list[UUID] = []
    for key in storage.list(f"{READY}/"):
        if not key.endswith("/manifest.json"):
            continue
        try:
            manifest = read_model(storage, key, Manifest)
        except Exception:
            logger.warning("publisher_manifest_invalid", extra={"key": key})
            continue
        if manifest.status is not ManifestStatus.APPROVED:
            continue
        if manifest.scheduled_at > now:
            continue
        job = db.get(Job, manifest.job_id)
        if job is None:
            continue
        if JobState(job.status) not in {JobState.SCHEDULED, JobState.APPROVED}:
            continue
        if check_idempotency(db, job) is not None:
            continue
        due.append(manifest.job_id)
        if len(due) >= limit:
            break
    return due


# -- main entry point --------------------------------------------------------
def publish_job(
    db: Session,
    storage: HandoffStorage,
    job_id: UUID,
    *,
    dry_run: bool = False,
    runtime: PublisherRuntime | None = None,
    settings: PublisherSettings | None = None,
    now: datetime | None = None,
) -> PublishOutcome:
    """Publish (or rehearse) one job. See the module docstring for the contract."""
    settings = settings or get_publisher_settings()
    runtime = runtime or build_runtime(settings)
    now = now or _now()

    job = db.get(Job, job_id, with_for_update=True)
    if job is None:
        raise JobNotFound(f"Job {job_id} not found")

    manifest = load_manifest(storage, job_id)
    validate_manifest(manifest, job, now=now, require_schedule=not dry_run)

    skip_reason = check_idempotency(db, job)
    if skip_reason is not None:
        logger.info(
            "publisher_skipped",
            extra={"job_id": str(job.id), "reason": skip_reason},
        )
        return PublishOutcome(
            PublishOutcomeStatus.SKIPPED, job_id=job.id, detail=skip_reason
        )

    account_row = _account_row(db, manifest)
    if account_row is not None and account_row.login_status in _BLOCKED_LOGIN_STATES:
        detail = (
            f"Connected account '{account_row.profile_ref}' is "
            f"{account_row.login_status.value}; log in manually first"
        )
        runtime.alerter.send(
            Alert(
                kind="login_required",
                message=detail,
                job_id=str(job.id),
                platform=manifest.platform.value,
            )
        )
        return PublishOutcome(
            PublishOutcomeStatus.HUMAN_INTERVENTION_REQUIRED,
            job_id=job.id,
            detail=detail,
        )

    if not dry_run:
        try:
            check_rate_limits(
                db,
                platform=manifest.platform,
                channel_id=manifest.channel_id,
                daily_cap=_daily_cap(db, manifest, settings),
                min_gap_minutes=settings.min_gap_minutes,
                now=now,
            )
        except SafetyError as exc:
            logger.info(
                "publisher_deferred",
                extra={"job_id": str(job.id), "reason": str(exc)},
            )
            return PublishOutcome(
                PublishOutcomeStatus.DEFERRED, job_id=job.id, detail=str(exc)
            )

    # -- preflight: media + browser profile ----------------------------------
    try:
        media = resolve_media(storage, job.id)
        account = _account_for(db, manifest)
        driver = runtime.driver_factory(account, manifest.platform)
    except Exception as exc:
        logger.exception("publisher_preflight_failed", extra={"job_id": str(job.id)})
        runtime.alerter.send(
            Alert(
                kind="publish_preflight_failed",
                message=str(exc),
                job_id=str(job.id),
                platform=manifest.platform.value,
            )
        )
        if not dry_run:
            _write_error(
                storage,
                job,
                kind="preflight",
                message=str(exc),
                attempts=0,
                screenshots=[],
                platform=manifest.platform,
            )
            _transition(db, job, JobState.FAILED, reason=f"preflight failed: {exc}")
        return PublishOutcome(
            PublishOutcomeStatus.FAILED, job_id=job.id, detail=str(exc)
        )

    publish_log: PublishLog | None = None
    all_screenshots: list[str] = []
    attempts = 0
    try:
        if not dry_run:
            if JobState(job.status) is JobState.APPROVED:
                _transition(db, job, JobState.SCHEDULED, reason="approved manifest scheduled")
            _transition(db, job, JobState.PUBLISHING, reason="publisher started browser flow")
            publish_log = PublishLog(
                job_id=job.id,
                platform=manifest.platform,
                status=PublishStatus.STARTED,
                screenshots=[],
            )
            db.add(publish_log)
            db.commit()
            db.refresh(publish_log)

        flow = FLOWS[manifest.platform]
        result: FlowResult | None = None
        last_error: Exception | None = None

        while attempts < MAX_ATTEMPTS:
            attempts += 1
            ctx = FlowContext(
                driver=driver,
                manifest=manifest,
                video_path=str(media.video_path),
                thumbnail_path=str(media.thumbnail_path) if media.thumbnail_path else None,
                dry_run=dry_run,
                screenshots_dir=settings.screenshots_dir / str(job.id) / f"attempt-{attempts}",
                job_id=str(job.id),
            )
            try:
                result = flow(ctx)
                all_screenshots.extend(ctx.screenshots)
                break
            except HumanInterventionRequired as exc:
                all_screenshots.extend(ctx.screenshots)
                return _handle_human_intervention(
                    db,
                    storage,
                    job,
                    manifest,
                    publish_log,
                    runtime,
                    reason=exc.reason,
                    screenshot=exc.screenshot,
                    screenshots=all_screenshots,
                    attempts=attempts,
                    dry_run=dry_run,
                )
            except Exception as exc:
                all_screenshots.extend(ctx.screenshots)
                last_error = exc
                logger.warning(
                    "publisher_attempt_failed",
                    extra={
                        "job_id": str(job.id),
                        "attempt": attempts,
                        "error": type(exc).__name__,
                        "final_clicked": ctx.final_action_attempted,
                    },
                )
                if ctx.final_action_attempted:
                    # The Publish/Share click may have landed: never retry.
                    return _handle_human_intervention(
                        db,
                        storage,
                        job,
                        manifest,
                        publish_log,
                        runtime,
                        reason=(
                            f"Flow failed after the final click, outcome unknown: {exc}"
                        ),
                        screenshot=ctx.screenshots[-1] if ctx.screenshots else None,
                        screenshots=all_screenshots,
                        attempts=attempts,
                        dry_run=dry_run,
                    )
                if attempts >= MAX_ATTEMPTS:
                    break

        if result is None:
            return _handle_failure(
                db,
                storage,
                job,
                manifest,
                publish_log,
                runtime,
                error=last_error or PublishError("flow did not complete"),
                screenshots=all_screenshots,
                attempts=attempts,
                dry_run=dry_run,
            )

        if dry_run:
            return PublishOutcome(
                PublishOutcomeStatus.DRY_RUN,
                job_id=job.id,
                detail="dry run stopped before the final publish/share click",
                steps=result.steps,
                screenshots=result.screenshots,
                attempts=attempts,
            )

        # -- success ---------------------------------------------------------
        url = result.published_url or driver.current_url
        published_at = _now()
        assert publish_log is not None
        publish_log.status = PublishStatus.PUBLISHED
        publish_log.url = url
        publish_log.screenshots = all_screenshots
        publish_log.published_at = published_at
        if account_row is not None:
            account_row.login_status = LoginStatus.LOGGED_IN
            account_row.last_checked_at = published_at
        db.commit()
        db.refresh(publish_log)

        try:
            _write_success_artifacts(
                storage,
                job,
                manifest,
                publish_log,
                result,
                url=url,
                published_at=published_at,
                attempts=attempts,
            )
        except Exception:
            logger.exception("publisher_artifacts_failed", extra={"job_id": str(job.id)})
            runtime.alerter.send(
                Alert(
                    kind="publish_artifacts_failed",
                    message="Post succeeded but handoff artifacts could not be written",
                    job_id=str(job.id),
                    platform=manifest.platform.value,
                )
            )

        _transition(db, job, JobState.PUBLISHED, reason=f"published on {manifest.platform.value}")
        logger.info(
            "publisher_published",
            extra={"job_id": str(job.id), "platform": manifest.platform.value, "url": url},
        )
        return PublishOutcome(
            PublishOutcomeStatus.PUBLISHED,
            job_id=job.id,
            detail=f"published on {manifest.platform.value}",
            url=url,
            publish_log_id=publish_log.id,
            steps=result.steps,
            screenshots=all_screenshots,
            attempts=attempts,
        )
    finally:
        close = getattr(driver, "close", None)
        if callable(close):
            close()


def _handle_failure(
    db: Session,
    storage: HandoffStorage,
    job: Job,
    manifest: Manifest,
    publish_log: PublishLog | None,
    runtime: PublisherRuntime,
    *,
    error: Exception,
    screenshots: list[str],
    attempts: int,
    dry_run: bool,
) -> PublishOutcome:
    message = f"{type(error).__name__}: {error}"
    if publish_log is not None:
        publish_log.status = PublishStatus.FAILED
        publish_log.screenshots = screenshots
        db.commit()
    if not dry_run:
        _write_error(
            storage,
            job,
            kind="publish_failed",
            message=message,
            attempts=attempts,
            screenshots=screenshots,
            platform=manifest.platform,
        )
    runtime.alerter.send(
        Alert(
            kind="publish_failed",
            message=message,
            job_id=str(job.id),
            platform=manifest.platform.value,
            screenshot=screenshots[-1] if screenshots else None,
        )
    )
    if not dry_run:
        _transition(db, job, JobState.FAILED, reason=message)
    return PublishOutcome(
        PublishOutcomeStatus.FAILED,
        job_id=job.id,
        detail=message,
        publish_log_id=publish_log.id if publish_log is not None else None,
        screenshots=screenshots,
        attempts=attempts,
    )


def _handle_human_intervention(
    db: Session,
    storage: HandoffStorage,
    job: Job,
    manifest: Manifest,
    publish_log: PublishLog | None,
    runtime: PublisherRuntime,
    *,
    reason: str,
    screenshot: str | None,
    screenshots: list[str],
    attempts: int,
    dry_run: bool,
) -> PublishOutcome:
    """Stop, alert and leave the job in PUBLISHING for a human to inspect."""
    if publish_log is not None:
        publish_log.status = PublishStatus.FAILED
        publish_log.screenshots = screenshots
        db.commit()
    if not dry_run:
        _write_error(
            storage,
            job,
            kind="human_intervention_required",
            message=reason,
            attempts=attempts,
            screenshots=screenshots,
            platform=manifest.platform,
        )
    runtime.alerter.send(
        Alert(
            kind="human_intervention_required",
            message=reason,
            job_id=str(job.id),
            platform=manifest.platform.value,
            screenshot=screenshot,
        )
    )
    account = _account_row(db, manifest)
    if account is not None:
        account.login_status = (
            LoginStatus.CAPTCHA if "captcha" in reason.lower() else LoginStatus.EXPIRED
        )
        account.last_checked_at = _now()
        db.commit()
    # Deliberately no FAILED transition: a human must check the account.
    return PublishOutcome(
        PublishOutcomeStatus.HUMAN_INTERVENTION_REQUIRED,
        job_id=job.id,
        detail=reason,
        publish_log_id=publish_log.id if publish_log is not None else None,
        screenshots=screenshots,
        attempts=attempts,
    )
