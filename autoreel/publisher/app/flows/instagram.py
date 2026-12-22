"""Instagram Reels upload flow.

Ordered steps: Instagram -> Create -> Reel -> upload -> crop/edit Next ->
caption + hashtags -> cover -> Share.

The final Share click is the only irreversible step; dry-run stops before it.
Selectors are best-effort against the current Instagram web UI.
"""

from __future__ import annotations

from shared.schemas.common import Platform

from app.flows.common import FlowContext, FlowResult, Step, run_steps

INSTAGRAM_URL = "https://www.instagram.com/"

NEW_POST_BUTTON = "svg[aria-label='New post']"
REEL_OPTION = "div[role='button']:has-text('Reel')"
VIDEO_INPUT = "input[type='file']"
NEXT_BUTTON = "div[role='button']:has-text('Next')"
CAPTION_BOX = "div[aria-label='Write a caption...']"
COVER_BUTTON = "div[role='button']:has-text('Cover')"
COVER_INPUT = "input[type='file'][accept='image/*']"
SHARE_BUTTON = "div[role='button']:has-text('Share')"

#: Every selector the flow touches, for the scriptable mock driver.
REQUIRED_SELECTORS: frozenset[str] = frozenset(
    {
        NEW_POST_BUTTON,
        REEL_OPTION,
        VIDEO_INPUT,
        NEXT_BUTTON,
        CAPTION_BOX,
        COVER_BUTTON,
        COVER_INPUT,
        SHARE_BUTTON,
    }
)


def _open_instagram(ctx: FlowContext) -> None:
    ctx.driver.goto(INSTAGRAM_URL)
    ctx.screenshot("instagram_01_home")


def _start_reel(ctx: FlowContext) -> None:
    ctx.driver.click(NEW_POST_BUTTON)
    ctx.driver.click(REEL_OPTION)
    ctx.screenshot("instagram_02_reel_dialog")


def _upload_video(ctx: FlowContext) -> None:
    ctx.driver.upload(VIDEO_INPUT, ctx.video_path)
    ctx.driver.wait(2.0)
    ctx.screenshot("instagram_03_video_uploaded")


def _crop_and_edit(ctx: FlowContext) -> None:
    ctx.driver.click(NEXT_BUTTON)  # crop
    ctx.driver.click(NEXT_BUTTON)  # filters / edit
    ctx.screenshot("instagram_04_edit")


def _fill_caption(ctx: FlowContext) -> None:
    caption = f"{ctx.manifest.description}\n\n{ctx.hashtags_text}".strip()
    ctx.driver.click(CAPTION_BOX)
    ctx.driver.type(CAPTION_BOX, caption)
    ctx.screenshot("instagram_05_caption")


def _edit_cover(ctx: FlowContext) -> None:
    if not ctx.thumbnail_path:
        return
    ctx.driver.click(COVER_BUTTON)
    ctx.driver.upload(COVER_INPUT, ctx.thumbnail_path)
    ctx.screenshot("instagram_06_cover")


def _share(ctx: FlowContext) -> None:
    # From here on a retry could double-post, so the service never retries.
    ctx.final_action_attempted = True
    ctx.driver.click(SHARE_BUTTON)
    ctx.driver.wait(3.0)
    ctx.published_url = ctx.driver.current_url
    ctx.screenshot("instagram_07_shared")


INSTAGRAM_STEPS: list[Step] = [
    Step("open_instagram", _open_instagram),
    Step("start_reel", _start_reel),
    Step("upload_video", _upload_video),
    Step("crop_and_edit", _crop_and_edit),
    Step("fill_caption", _fill_caption),
    Step("edit_cover", _edit_cover),
    Step("share", _share, final=True),
]


def run_instagram_reel(ctx: FlowContext) -> FlowResult:
    """Run the Instagram Reels flow (stops before Share on dry-run)."""
    return run_steps(ctx, Platform.INSTAGRAM, INSTAGRAM_STEPS)
