"""Vision loop: CAPTCHA stop, loop detection, domain allowlist, limits."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.browser.base import MockBrowserDriver
from app.loop import (
    DomainNotAllowed,
    HumanInterventionRequired,
    JobTimeout,
    LoopDetected,
    VisionLoop,
    ensure_allowed_domain,
)
from tests.conftest import ScriptedVision

START_URL = "https://studio.youtube.com/"


def make_loop(
    tmp_path: Path,
    vision: ScriptedVision,
    *,
    driver: MockBrowserDriver | None = None,
    alerts: list | None = None,
    **kwargs,
) -> VisionLoop:
    driver = driver or MockBrowserDriver(
        pages={START_URL: {"#ok"}}, start_url=START_URL
    )
    alerts = alerts if alerts is not None else []
    options = {
        "screenshot_dir": tmp_path / "shots",
        "job_id": "job-1",
        "platform": "youtube",
        "max_actions": 10,
        "timeout_seconds": 60,
        "alert": alerts.append,
    }
    options.update(kwargs)
    return VisionLoop(driver, vision, **options)


def test_captcha_stops_and_alerts(tmp_path: Path) -> None:
    vision = ScriptedVision(
        [{"action": "human_intervention", "reason": "CAPTCHA challenge detected"}]
    )
    alerts: list = []
    loop = make_loop(tmp_path, vision, alerts=alerts)

    with pytest.raises(HumanInterventionRequired) as excinfo:
        loop.run("upload the video")

    assert "CAPTCHA" in excinfo.value.reason
    assert excinfo.value.screenshot is not None
    assert Path(excinfo.value.screenshot).is_file()
    assert len(alerts) == 1
    assert alerts[0].kind == "human_intervention_required"
    assert alerts[0].job_id == "job-1"
    assert alerts[0].screenshot == excinfo.value.screenshot


def test_login_page_text_also_stops(tmp_path: Path) -> None:
    vision = ScriptedVision(
        [{"action": "click", "selector": "#ok", "reason": "Sign in required"}]
    )
    loop = make_loop(tmp_path, vision)
    with pytest.raises(HumanInterventionRequired):
        loop.run("upload the video")


def test_loop_detection_same_action_three_times(tmp_path: Path) -> None:
    repeated = {"action": "click", "selector": "#ok", "reason": "trying again"}
    vision = ScriptedVision([repeated, repeated, repeated])
    driver = MockBrowserDriver(pages={START_URL: {"#ok"}}, start_url=START_URL)
    loop = make_loop(tmp_path, vision, driver=driver)

    with pytest.raises(LoopDetected):
        loop.run("click the button")

    clicks = [a for a in driver.actions if a.kind == "click"]
    assert len(clicks) == 2  # the third identical action is refused, not executed


def test_domain_allowlist_rejects_before_navigation(tmp_path: Path) -> None:
    vision = ScriptedVision(
        [{"action": "goto", "text": "https://evil.example.com/upload", "reason": "go"}]
    )
    driver = MockBrowserDriver(pages={START_URL: {"#ok"}}, start_url=START_URL)
    loop = make_loop(tmp_path, vision, driver=driver)

    with pytest.raises(DomainNotAllowed):
        loop.run("upload the video")

    assert driver.current_url == START_URL
    assert not [a for a in driver.actions if a.kind == "goto"]


def test_allowed_domains_accept_subdomains() -> None:
    assert ensure_allowed_domain("https://studio.youtube.com/channel/1") == "studio.youtube.com"
    assert ensure_allowed_domain("https://www.youtube.com/watch?v=1") == "www.youtube.com"
    assert ensure_allowed_domain("https://instagram.com/reel") == "instagram.com"
    with pytest.raises(DomainNotAllowed):
        ensure_allowed_domain("https://youtube.com.evil.example/")


def test_successful_loop_clicks_then_done(tmp_path: Path) -> None:
    vision = ScriptedVision(
        [
            {"action": "click", "selector": "#ok", "reason": "open"},
            {"action": "done", "reason": "uploaded"},
        ]
    )
    driver = MockBrowserDriver(pages={START_URL: {"#ok"}}, start_url=START_URL)
    loop = make_loop(tmp_path, vision, driver=driver)

    result = loop.run("upload the video")

    assert result.done
    assert result.done_reason == "uploaded"
    assert len(result.actions) == 1
    assert len(vision.prompts) == 2
    assert "upload the video" in vision.prompts[0]
    assert "Allowed domains" in vision.prompts[0]


def test_per_job_timeout(tmp_path: Path) -> None:
    vision = ScriptedVision([{"action": "click", "selector": "#ok", "reason": "x"}] * 5)
    ticks = iter([0.0, 0.0, 100.0])
    loop = make_loop(
        tmp_path, vision, timeout_seconds=10, clock=lambda: next(ticks)
    )
    with pytest.raises(JobTimeout):
        loop.run("upload the video")


def test_max_actions(tmp_path: Path) -> None:
    vision = ScriptedVision(
        [
            {"action": "click", "selector": "#ok", "reason": "a"},
            {"action": "wait", "text": "1", "reason": "b"},
            {"action": "click", "selector": "#ok", "reason": "c"},
        ]
    )
    loop = make_loop(tmp_path, vision, max_actions=3)
    from app.loop import MaxActionsExceeded

    with pytest.raises(MaxActionsExceeded):
        loop.run("upload the video")
