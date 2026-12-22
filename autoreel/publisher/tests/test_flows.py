"""Platform flows: ordered steps and dry-run stopping before Publish/Share."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from shared.schemas.common import ManifestStatus, Platform, VideoFormat
from shared.schemas.manifest import Manifest

from app.browser.base import MockBrowserDriver
from app.flows.common import FlowContext
from app.flows.instagram import (
    INSTAGRAM_URL,
    REQUIRED_SELECTORS as INSTAGRAM_SELECTORS,
    SHARE_BUTTON,
    run_instagram_reel,
)
from app.flows.youtube import (
    PUBLISH_BUTTON,
    REQUIRED_SELECTORS as YOUTUBE_SELECTORS,
    STUDIO_URL,
    run_youtube_upload,
)
from shared.db.models import Job


def make_context(
    tmp_path: Path,
    job: Job,
    manifest: Manifest,
    driver: MockBrowserDriver,
    *,
    dry_run: bool,
) -> FlowContext:
    video = tmp_path / "video.mp4"
    video.write_bytes(b"video")
    thumbnail = tmp_path / "thumbnail.jpg"
    thumbnail.write_bytes(b"thumb")
    return FlowContext(
        driver=driver,
        manifest=manifest,
        video_path=str(video),
        thumbnail_path=str(thumbnail),
        dry_run=dry_run,
        screenshots_dir=tmp_path / "shots",
        job_id=str(job.id),
    )


def test_youtube_dry_run_stops_before_publish(tmp_path, job, manifest) -> None:
    driver = MockBrowserDriver(
        pages={STUDIO_URL: set(YOUTUBE_SELECTORS)}, start_url=STUDIO_URL
    )
    ctx = make_context(tmp_path, job, manifest, driver, dry_run=True)

    result = run_youtube_upload(ctx)

    assert result.dry_run
    assert result.final_action_attempted is False
    assert result.published_url is None
    assert "publish:skipped(dry_run)" in result.steps
    assert [step for step in result.steps if step == "publish"] == []
    publish_clicks = [
        action
        for action in driver.actions
        if action.kind == "click" and action.target == PUBLISH_BUTTON
    ]
    assert publish_clicks == []
    # Every earlier step ran, including upload + disclosure + visibility.
    for expected in (
        "open_studio",
        "start_upload",
        "upload_video",
        "fill_details",
        "set_audience",
        "set_ai_disclosure",
        "set_visibility",
    ):
        assert expected in result.steps
    uploads = [a for a in driver.actions if a.kind == "upload"]
    assert len(uploads) == 2  # video + thumbnail
    assert result.screenshots


def test_youtube_publish_click_when_not_dry_run(tmp_path, job, manifest) -> None:
    driver = MockBrowserDriver(
        pages={STUDIO_URL: set(YOUTUBE_SELECTORS)}, start_url=STUDIO_URL
    )
    driver.navigations[PUBLISH_BUTTON] = "https://studio.youtube.com/video/abc123/edit"
    ctx = make_context(tmp_path, job, manifest, driver, dry_run=False)

    result = run_youtube_upload(ctx)

    assert result.final_action_attempted
    assert result.published_url == "https://studio.youtube.com/video/abc123/edit"
    assert "publish" in result.steps


def test_instagram_dry_run_stops_before_share(tmp_path, job) -> None:
    instagram_manifest = Manifest(
        job_id=job.id,
        channel_id=job.channel_id,
        platform=Platform.INSTAGRAM,
        format=VideoFormat.SHORT,
        title="Reel",
        description="Reel description",
        hashtags=["#reels"],
        scheduled_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        status=ManifestStatus.APPROVED,
    )
    driver = MockBrowserDriver(
        pages={INSTAGRAM_URL: set(INSTAGRAM_SELECTORS)}, start_url=INSTAGRAM_URL
    )
    ctx = make_context(tmp_path, job, instagram_manifest, driver, dry_run=True)

    result = run_instagram_reel(ctx)

    assert result.dry_run
    assert result.final_action_attempted is False
    assert "share:skipped(dry_run)" in result.steps
    share_clicks = [
        action
        for action in driver.actions
        if action.kind == "click" and action.target == SHARE_BUTTON
    ]
    assert share_clicks == []
    caption_types = [a for a in driver.actions if a.kind == "type"]
    assert any("#reels" in (a.value or "") for a in caption_types)
