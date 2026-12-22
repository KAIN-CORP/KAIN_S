"""Connected-account login status gates the browser and is updated by outcomes."""

from __future__ import annotations

from sqlalchemy.orm import Session

from shared.db.models import ConnectedAccount, Job, LoginStatus, PublishLog
from shared.schemas.common import Platform
from shared.storage import LocalStorage

from app.config import PublisherSettings
from app.flows.youtube import PUBLISH_BUTTON
from app.loop import HumanInterventionRequired
from app.service import PublishOutcomeStatus, publish_job
from tests.conftest import (
    RecordingAlerter,
    ScriptedVision,
    make_runtime,
    write_ready_manifest,
    youtube_driver,
)


def add_account(db: Session, job: Job, status: LoginStatus) -> ConnectedAccount:
    account = ConnectedAccount(
        channel_id=job.channel_id,
        platform=Platform.YOUTUBE,
        profile_ref="yt-test-account",
        login_status=status,
    )
    db.add(account)
    db.commit()
    db.refresh(account)
    return account


def test_expired_login_stops_before_browser(
    db: Session, storage: LocalStorage, job: Job, publisher_settings: PublisherSettings
) -> None:
    write_ready_manifest(storage, job)
    add_account(db, job, LoginStatus.EXPIRED)
    driver = youtube_driver()
    alerter = RecordingAlerter()

    outcome = publish_job(
        db,
        storage,
        job.id,
        dry_run=False,
        runtime=make_runtime(driver, vision=ScriptedVision([]), alerter=alerter),
        settings=publisher_settings,
    )

    assert outcome.status is PublishOutcomeStatus.HUMAN_INTERVENTION_REQUIRED
    assert "log in" in outcome.detail.lower()
    assert alerter.alerts[-1].kind == "login_required"
    assert driver.actions == []
    assert db.query(PublishLog).count() == 0


def test_success_marks_account_logged_in(
    db: Session, storage: LocalStorage, job: Job, publisher_settings: PublisherSettings
) -> None:
    write_ready_manifest(storage, job)
    account = add_account(db, job, LoginStatus.UNKNOWN)
    driver = youtube_driver()
    driver.navigations[PUBLISH_BUTTON] = "https://studio.youtube.com/video/abc123/edit"

    outcome = publish_job(
        db,
        storage,
        job.id,
        dry_run=False,
        runtime=make_runtime(driver, vision=ScriptedVision([]), alerter=RecordingAlerter()),
        settings=publisher_settings,
    )

    assert outcome.status is PublishOutcomeStatus.PUBLISHED
    db.refresh(account)
    assert account.login_status is LoginStatus.LOGGED_IN
    assert account.last_checked_at is not None


def test_captcha_marks_account_for_human(
    db: Session, storage: LocalStorage, job: Job, publisher_settings: PublisherSettings
) -> None:
    write_ready_manifest(storage, job)
    account = add_account(db, job, LoginStatus.LOGGED_IN)
    driver = youtube_driver()
    driver.failures[PUBLISH_BUTTON] = HumanInterventionRequired("CAPTCHA challenge")

    outcome = publish_job(
        db,
        storage,
        job.id,
        dry_run=False,
        runtime=make_runtime(driver, vision=ScriptedVision([]), alerter=RecordingAlerter()),
        settings=publisher_settings,
    )

    assert outcome.status is PublishOutcomeStatus.HUMAN_INTERVENTION_REQUIRED
    db.refresh(account)
    assert account.login_status is LoginStatus.CAPTCHA
