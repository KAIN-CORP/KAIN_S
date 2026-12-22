"""Publish orchestration: dry run, idempotency, caps, success, failure, human stop."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from shared.db.models import Channel, Job, PublishLog, PublishStatus
from shared.handoff import FAILED, PUBLISHED, READY, job_key, read_json, read_model, write_model
from shared.schemas.common import ManifestStatus, Platform, VideoFormat
from shared.schemas.manifest import Manifest
from shared.state_machine import JobState
from shared.storage import LocalStorage

from app.config import PublisherSettings
from app.flows.youtube import CREATE_BUTTON, PUBLISH_BUTTON, STUDIO_URL
from app.loop import HumanInterventionRequired
from app.service import (
    ManifestInvalid,
    PublishOutcomeStatus,
    find_due_jobs,
    publish_job,
)
from tests.conftest import (
    RecordingAlerter,
    ScriptedVision,
    make_job,
    make_runtime,
    write_ready_manifest,
    youtube_driver,
)


def seed_published_log(
    db: Session,
    channel: Channel,
    *,
    count: int = 1,
    published_at: datetime | None = None,
) -> None:
    """Create ``count`` successful publishes on the channel (other jobs)."""
    for _ in range(count):
        other = make_job(db, channel, status=JobState.PUBLISHED)
        db.add(
            PublishLog(
                job_id=other.id,
                platform=Platform.YOUTUBE,
                status=PublishStatus.PUBLISHED,
                url="https://youtube.com/watch?v=old",
                screenshots=[],
                published_at=published_at or datetime.now(timezone.utc),
            )
        )
    db.commit()


def run(
    db: Session,
    storage: LocalStorage,
    job: Job,
    settings: PublisherSettings,
    *,
    driver=None,
    alerter: RecordingAlerter | None = None,
    dry_run: bool = False,
):
    driver = driver or youtube_driver()
    alerter = alerter or RecordingAlerter()
    runtime = make_runtime(driver, vision=ScriptedVision([]), alerter=alerter)
    outcome = publish_job(
        db, storage, job.id, dry_run=dry_run, runtime=runtime, settings=settings
    )
    return outcome, driver, alerter


def test_dry_run_does_not_touch_state(
    db: Session, storage: LocalStorage, job: Job, publisher_settings: PublisherSettings
) -> None:
    write_ready_manifest(storage, job)

    outcome, driver, _ = run(db, storage, job, publisher_settings, dry_run=True)

    assert outcome.status is PublishOutcomeStatus.DRY_RUN
    assert "publish:skipped(dry_run)" in outcome.steps
    assert json.loads(json.dumps(outcome.as_dict()))["status"] == "dry_run"  # Celery-safe
    assert db.get(Job, job.id).status is JobState.SCHEDULED
    assert db.query(PublishLog).count() == 0
    assert not storage.exists(job_key(PUBLISHED, job.id, "publish_log.json"))
    assert not [a for a in driver.actions if a.kind == "click" and a.target == PUBLISH_BUTTON]


def test_idempotent_no_double_post(
    db: Session, storage: LocalStorage, job: Job, publisher_settings: PublisherSettings
) -> None:
    write_ready_manifest(storage, job)
    db.add(
        PublishLog(
            job_id=job.id,
            platform=Platform.YOUTUBE,
            status=PublishStatus.PUBLISHED,
            url="https://youtube.com/watch?v=done",
            screenshots=[],
            published_at=datetime.now(timezone.utc),
        )
    )
    db.commit()

    outcome, driver, _ = run(db, storage, job, publisher_settings)

    assert outcome.status is PublishOutcomeStatus.SKIPPED
    assert driver.actions == []
    assert db.get(Job, job.id).status is JobState.SCHEDULED


def test_publishing_job_with_failed_log_is_not_retried(
    db: Session, storage: LocalStorage, job: Job, publisher_settings: PublisherSettings
) -> None:
    job.status = JobState.PUBLISHING
    db.commit()
    write_ready_manifest(storage, job)
    db.add(
        PublishLog(
            job_id=job.id,
            platform=Platform.YOUTUBE,
            status=PublishStatus.FAILED,
            url=None,
            screenshots=[],
        )
    )
    db.commit()

    outcome, driver, _ = run(db, storage, job, publisher_settings)

    assert outcome.status is PublishOutcomeStatus.SKIPPED
    assert driver.actions == []


def test_daily_cap_defers(
    db: Session,
    storage: LocalStorage,
    job: Job,
    channel: Channel,
    publisher_settings: PublisherSettings,
) -> None:
    write_ready_manifest(storage, job)
    seed_published_log(db, channel, count=channel.daily_quota)

    outcome, driver, _ = run(db, storage, job, publisher_settings)

    assert outcome.status is PublishOutcomeStatus.DEFERRED
    assert "Daily cap" in outcome.detail
    assert driver.actions == []
    assert db.get(Job, job.id).status is JobState.SCHEDULED


def test_minimum_gap_defers(
    db: Session,
    storage: LocalStorage,
    job: Job,
    channel: Channel,
    publisher_settings: PublisherSettings,
) -> None:
    write_ready_manifest(storage, job)
    seed_published_log(
        db, channel, count=1, published_at=datetime.now(timezone.utc) - timedelta(minutes=5)
    )

    outcome, driver, _ = run(db, storage, job, publisher_settings)

    assert outcome.status is PublishOutcomeStatus.DEFERRED
    assert "Minimum gap" in outcome.detail
    assert driver.actions == []


def test_successful_publish_transitions_and_writes_artifacts(
    db: Session, storage: LocalStorage, job: Job, publisher_settings: PublisherSettings
) -> None:
    write_ready_manifest(storage, job)
    driver = youtube_driver()
    driver.navigations[PUBLISH_BUTTON] = "https://studio.youtube.com/video/abc123/edit"

    outcome, driver, _ = run(db, storage, job, publisher_settings, driver=driver)

    assert outcome.status is PublishOutcomeStatus.PUBLISHED
    assert outcome.url == "https://studio.youtube.com/video/abc123/edit"
    db.refresh(job)
    assert job.status is JobState.PUBLISHED
    log = db.query(PublishLog).one()
    assert log.status is PublishStatus.PUBLISHED
    assert log.url == outcome.url
    assert log.published_at is not None
    assert log.screenshots

    published_manifest = read_model(
        storage, job_key(PUBLISHED, job.id, "manifest.json"), Manifest
    )
    assert published_manifest.status is ManifestStatus.PUBLISHED
    payload = read_json(storage, job_key(PUBLISHED, job.id, "publish_log.json"))
    assert payload["url"] == outcome.url
    assert payload["attempts"] == 1
    assert payload["dry_run"] is False
    assert not storage.exists(job_key(FAILED, job.id, "error.json"))


def test_failure_retries_once_then_fails(
    db: Session, storage: LocalStorage, job: Job, publisher_settings: PublisherSettings
) -> None:
    write_ready_manifest(storage, job)
    driver = youtube_driver()
    driver.pages[STUDIO_URL].discard(CREATE_BUTTON)

    outcome, driver, alerter = run(db, storage, job, publisher_settings, driver=driver)

    assert outcome.status is PublishOutcomeStatus.FAILED
    assert outcome.attempts == 2
    db.refresh(job)
    assert job.status is JobState.FAILED
    assert db.query(PublishLog).one().status is PublishStatus.FAILED
    assert storage.exists(job_key(FAILED, job.id, "error.json"))
    assert alerter.alerts and alerter.alerts[-1].kind == "publish_failed"
    gotos = [a for a in driver.actions if a.kind == "goto"]
    assert len(gotos) == 2  # one retry


def test_human_intervention_keeps_publishing_and_alerts(
    db: Session, storage: LocalStorage, job: Job, publisher_settings: PublisherSettings
) -> None:
    write_ready_manifest(storage, job)
    driver = youtube_driver()
    driver.failures[PUBLISH_BUTTON] = HumanInterventionRequired(
        "2FA verification code required"
    )

    outcome, driver, alerter = run(db, storage, job, publisher_settings, driver=driver)

    assert outcome.status is PublishOutcomeStatus.HUMAN_INTERVENTION_REQUIRED
    db.refresh(job)
    assert job.status is JobState.PUBLISHING  # a human must inspect the account
    assert db.query(PublishLog).one().status is PublishStatus.FAILED
    assert storage.exists(job_key(FAILED, job.id, "error.json"))
    assert alerter.alerts[-1].kind == "human_intervention_required"
    assert "2FA" in alerter.alerts[-1].message


def test_dry_run_failure_does_not_mutate_state(
    db: Session, storage: LocalStorage, job: Job, publisher_settings: PublisherSettings
) -> None:
    write_ready_manifest(storage, job)
    driver = youtube_driver()
    driver.pages[STUDIO_URL].discard(CREATE_BUTTON)

    outcome, _, alerter = run(
        db, storage, job, publisher_settings, driver=driver, dry_run=True
    )

    assert outcome.status is PublishOutcomeStatus.FAILED
    assert db.get(Job, job.id).status is JobState.SCHEDULED
    assert db.query(PublishLog).count() == 0
    assert not storage.exists(job_key(FAILED, job.id, "error.json"))
    assert alerter.alerts  # the owner is still told


def test_manifest_must_be_approved(
    db: Session, storage: LocalStorage, job: Job, publisher_settings: PublisherSettings
) -> None:
    write_ready_manifest(storage, job, status=ManifestStatus.DRAFT)
    with pytest.raises(ManifestInvalid):
        run(db, storage, job, publisher_settings, dry_run=True)


def test_manifest_must_be_due_for_real_runs(
    db: Session, storage: LocalStorage, job: Job, publisher_settings: PublisherSettings
) -> None:
    write_ready_manifest(
        storage, job, scheduled_at=datetime.now(timezone.utc) + timedelta(days=1)
    )
    with pytest.raises(ManifestInvalid):
        run(db, storage, job, publisher_settings)
    # ... but a manual dry run may still rehearse it.
    outcome, _, _ = run(db, storage, job, publisher_settings, dry_run=True)
    assert outcome.status is PublishOutcomeStatus.DRY_RUN


def test_find_due_jobs_filters(
    db: Session, storage: LocalStorage, channel: Channel
) -> None:
    due = make_job(db, channel)
    write_ready_manifest(storage, due)

    future = make_job(db, channel)
    write_ready_manifest(
        storage, future, scheduled_at=datetime.now(timezone.utc) + timedelta(days=1)
    )

    draft = make_job(db, channel)
    write_ready_manifest(storage, draft, status=ManifestStatus.DRAFT)

    already = make_job(db, channel, status=JobState.PUBLISHED)
    write_ready_manifest(storage, already)

    logged = make_job(db, channel)
    write_ready_manifest(storage, logged)
    db.add(
        PublishLog(
            job_id=logged.id,
            platform=Platform.YOUTUBE,
            status=PublishStatus.PUBLISHED,
            url="https://youtube.com/watch?v=x",
            screenshots=[],
            published_at=datetime.now(timezone.utc),
        )
    )
    db.commit()

    orphan = Manifest(
        job_id=uuid4(),  # no matching Job row
        channel_id=channel.id,
        platform=Platform.YOUTUBE,
        format=VideoFormat.SHORT,
        title="Orphan",
        scheduled_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        status=ManifestStatus.APPROVED,
    )
    write_model(storage, job_key(READY, orphan.job_id, "manifest.json"), orphan)

    assert find_due_jobs(db, storage) == [due.id]
