"""YouTube Studio upload flow.

Ordered steps: Studio -> Create -> Upload -> title -> description -> thumbnail
-> audience -> altered-content disclosure -> visibility/schedule -> Publish.

Selectors are best-effort against the current Studio UI and are centralized
here so they can be updated in one place when YouTube changes its markup. The
final Publish click is the only irreversible step; dry-run stops before it.
"""

from __future__ import annotations

from datetime import datetime, timezone

from shared.schemas.common import Platform

from app.flows.common import FlowContext, FlowError, FlowResult, Step, run_steps

STUDIO_URL = "https://studio.youtube.com"

CREATE_BUTTON = "ytcp-button#create-icon"
UPLOAD_MENU_ITEM = "tp-yt-paper-item#text-item-0"
VIDEO_INPUT = "input[type='file']"
TITLE_BOX = "#textbox"
DESCRIPTION_BOX = "#description-textarea #textbox"
THUMBNAIL_BUTTON = "#select-button"
THUMBNAIL_INPUT = "input#thumbnail-input"
MADE_FOR_KIDS_RADIO = "tp-yt-paper-radio-button[name='VIDEO_MADE_FOR_KIDS_NOT_MFK']"
ALTERED_CONTENT_YES = "tp-yt-paper-radio-button[name='ALTERED_CONTENT_YES']"
ALTERED_CONTENT_NO = "tp-yt-paper-radio-button[name='ALTERED_CONTENT_NO']"
PUBLIC_RADIO = "tp-yt-paper-radio-button[name='PUBLIC']"
SCHEDULE_RADIO = "tp-yt-paper-radio-button[name='SCHEDULE']"
SCHEDULE_DATE_INPUT = "#date-input"
SCHEDULE_TIME_INPUT = "#time-input"
NEXT_BUTTON = "#next-button"
PUBLISH_BUTTON = "#done-button"

#: Every selector the flow touches, for the scriptable mock driver.
REQUIRED_SELECTORS: frozenset[str] = frozenset(
    {
        CREATE_BUTTON,
        UPLOAD_MENU_ITEM,
        VIDEO_INPUT,
        TITLE_BOX,
        DESCRIPTION_BOX,
        THUMBNAIL_BUTTON,
        THUMBNAIL_INPUT,
        MADE_FOR_KIDS_RADIO,
        ALTERED_CONTENT_YES,
        ALTERED_CONTENT_NO,
        PUBLIC_RADIO,
        SCHEDULE_RADIO,
        SCHEDULE_DATE_INPUT,
        SCHEDULE_TIME_INPUT,
        NEXT_BUTTON,
        PUBLISH_BUTTON,
    }
)


def _open_studio(ctx: FlowContext) -> None:
    ctx.driver.goto(STUDIO_URL)
    ctx.screenshot("youtube_01_studio")


def _start_upload(ctx: FlowContext) -> None:
    ctx.driver.click(CREATE_BUTTON)
    ctx.driver.click(UPLOAD_MENU_ITEM)
    ctx.screenshot("youtube_02_upload_dialog")


def _upload_video(ctx: FlowContext) -> None:
    ctx.driver.upload(VIDEO_INPUT, ctx.video_path)
    ctx.driver.wait(2.0)
    ctx.screenshot("youtube_03_video_uploaded")


def _fill_details(ctx: FlowContext) -> None:
    ctx.driver.click(TITLE_BOX)
    ctx.driver.type(TITLE_BOX, ctx.manifest.title)
    ctx.driver.click(DESCRIPTION_BOX)
    description = ctx.manifest.description
    ctx.driver.type(DESCRIPTION_BOX, description)
    ctx.screenshot("youtube_04_details")


def _upload_thumbnail(ctx: FlowContext) -> None:
    if not ctx.thumbnail_path:
        return
    ctx.driver.click(THUMBNAIL_BUTTON)
    ctx.driver.upload(THUMBNAIL_INPUT, ctx.thumbnail_path)
    ctx.screenshot("youtube_05_thumbnail")


def _set_audience(ctx: FlowContext) -> None:
    ctx.driver.click(MADE_FOR_KIDS_RADIO)
    ctx.driver.click(NEXT_BUTTON)
    ctx.screenshot("youtube_06_audience")


def _set_ai_disclosure(ctx: FlowContext) -> None:
    selector = ALTERED_CONTENT_YES if ctx.manifest.ai_disclosure else ALTERED_CONTENT_NO
    ctx.driver.click(selector)
    ctx.driver.click(NEXT_BUTTON)
    ctx.screenshot("youtube_07_disclosure")


def _set_visibility(ctx: FlowContext) -> None:
    scheduled_at = ctx.manifest.scheduled_at
    if scheduled_at.tzinfo is None:
        raise FlowError("scheduled_at must be timezone-aware")
    if scheduled_at > datetime.now(timezone.utc):
        ctx.driver.click(SCHEDULE_RADIO)
        ctx.driver.type(SCHEDULE_DATE_INPUT, scheduled_at.strftime("%Y-%m-%d"))
        ctx.driver.type(SCHEDULE_TIME_INPUT, scheduled_at.strftime("%H:%M"))
    else:
        ctx.driver.click(PUBLIC_RADIO)
    ctx.driver.click(NEXT_BUTTON)
    ctx.screenshot("youtube_08_visibility")


def _publish(ctx: FlowContext) -> None:
    # From here on a retry could double-post, so the service never retries.
    ctx.final_action_attempted = True
    ctx.driver.click(PUBLISH_BUTTON)
    ctx.driver.wait(3.0)
    ctx.published_url = ctx.driver.current_url
    ctx.screenshot("youtube_09_published")


YOUTUBE_STEPS: list[Step] = [
    Step("open_studio", _open_studio),
    Step("start_upload", _start_upload),
    Step("upload_video", _upload_video),
    Step("fill_details", _fill_details),
    Step("upload_thumbnail", _upload_thumbnail),
    Step("set_audience", _set_audience),
    Step("set_ai_disclosure", _set_ai_disclosure),
    Step("set_visibility", _set_visibility),
    Step("publish", _publish, final=True),
]


def run_youtube_upload(ctx: FlowContext) -> FlowResult:
    """Run the YouTube Studio upload flow (stops before Publish on dry-run)."""
    return run_steps(ctx, Platform.YOUTUBE, YOUTUBE_STEPS)
