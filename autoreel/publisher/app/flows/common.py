"""Shared flow machinery: context, steps and dry-run handling.

A flow is an ordered list of :class:`Step` functions over the driver. The last
step is the irreversible Publish/Share click and is marked ``final=True``:
dry-run mode skips exactly that step and nothing else.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from shared.schemas.common import Platform
from shared.schemas.manifest import Manifest

from app.browser.base import BrowserDriver


class FlowError(Exception):
    """A flow step could not complete."""


@dataclass
class FlowContext:
    """Everything one platform flow needs while it runs."""

    driver: BrowserDriver
    manifest: Manifest
    video_path: str
    thumbnail_path: str | None
    dry_run: bool
    screenshots_dir: Path
    job_id: str
    steps: list[str] = field(default_factory=list)
    screenshots: list[str] = field(default_factory=list)
    final_action_attempted: bool = False
    published_url: str | None = None

    @property
    def hashtags_text(self) -> str:
        return " ".join(self.manifest.hashtags)

    def screenshot(self, label: str) -> str:
        shot = self.driver.screenshot(self.screenshots_dir / f"{label}.png")
        self.screenshots.append(shot)
        return shot


@dataclass(frozen=True, slots=True)
class Step:
    """One named unit of a flow."""

    name: str
    run: Callable[[FlowContext], None]
    final: bool = False


@dataclass(frozen=True)
class FlowResult:
    """Summary of a finished (or dry-run) flow."""

    platform: Platform
    steps: list[str]
    screenshots: list[str]
    final_action_attempted: bool
    published_url: str | None
    dry_run: bool


def run_steps(ctx: FlowContext, platform: Platform, steps: list[Step]) -> FlowResult:
    """Run steps in order; in dry-run mode skip the final irreversible step."""
    for step in steps:
        if step.final and ctx.dry_run:
            ctx.steps.append(f"{step.name}:skipped(dry_run)")
            continue
        step.run(ctx)
        ctx.steps.append(step.name)
    return FlowResult(
        platform=platform,
        steps=list(ctx.steps),
        screenshots=list(ctx.screenshots),
        final_action_attempted=ctx.final_action_attempted,
        published_url=ctx.published_url,
        dry_run=ctx.dry_run,
    )
