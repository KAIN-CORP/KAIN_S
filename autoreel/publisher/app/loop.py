"""Vision-driven browser loop.

One iteration: screenshot -> vision model picks exactly ONE action as JSON
``{action, selector?, text?, reason}`` -> execute -> verify -> repeat.

Hard limits enforced here (never configurable away by the model):

* domain allowlist (``studio.youtube.com``, ``youtube.com``, ``instagram.com``),
* maximum number of actions per job,
* per-job timeout,
* loop detection (the same action + selector three times in a row),
* CAPTCHA / 2FA / "unusual activity" / login pages stop the job with
  :class:`HumanInterventionRequired` -- the loop never tries to bypass them.

Verification after an action means: the selector existed before acting, the
resulting URL is still on an allowed domain (or the run stops), and the next
iteration starts from a fresh screenshot.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from shared.providers.base import VisionProvider

from app.alerts import Alert
from app.browser.base import BrowserDriver

logger = logging.getLogger(__name__)

ALLOWED_DOMAINS: tuple[str, ...] = ("studio.youtube.com", "youtube.com", "instagram.com")

ALLOWED_ACTIONS = frozenset({"click", "type", "upload", "goto", "wait", "done"})

#: Action names the vision model uses to signal "a human must take over".
HUMAN_INTERVENTION_ACTIONS = frozenset(
    {"human_intervention", "captcha", "login", "2fa", "verification"}
)

#: Text that means a human must take over, even when the action looks normal.
INTERVENTION_KEYWORDS = (
    "captcha",
    "recaptcha",
    "2fa",
    "two-factor",
    "two factor",
    "verification code",
    "verify it's you",
    "unusual activity",
    "suspicious activity",
    "sign in",
    "sign-in",
    "log in",
    "login",
    "password",
    "security check",
    "identity",
)

#: URL fragments that indicate a login / challenge page after navigation.
LOGIN_URL_HINTS = (
    "login",
    "signin",
    "sign-in",
    "challenge",
    "checkpoint",
    "verify",
    "accounts.google",
)

_MAX_WAIT_SECONDS = 30.0


class LoopError(Exception):
    """Base class for a failed vision loop."""


class DomainNotAllowed(LoopError):
    """The model tried to navigate outside the allowlist."""


class LoopDetected(LoopError):
    """The model repeated the same action + selector too many times."""


class MaxActionsExceeded(LoopError):
    """The loop used its whole action budget without finishing."""


class JobTimeout(LoopError):
    """The per-job wall-clock budget expired."""


class InvalidVisionResponse(LoopError):
    """The vision model did not return a usable single-action JSON object."""


class HumanInterventionRequired(LoopError):
    """CAPTCHA / 2FA / login / unusual activity: stop and ask a human.

    The job is never failed automatically: it stays in PUBLISHING and the
    owner is alerted with a screenshot.
    """

    def __init__(self, reason: str, *, screenshot: str | None = None) -> None:
        self.reason = reason
        self.screenshot = screenshot
        super().__init__(reason)


@dataclass(frozen=True, slots=True)
class LoopAction:
    """One parsed decision from the vision model."""

    action: str
    selector: str | None = None
    text: str | None = None
    reason: str = ""

    def key(self) -> tuple[str, str | None]:
        return (self.action, self.selector)


@dataclass
class LoopResult:
    """What the loop did before finishing."""

    iterations: int = 0
    actions: list[LoopAction] = field(default_factory=list)
    screenshots: list[str] = field(default_factory=list)
    done_reason: str = ""
    done: bool = False


def ensure_allowed_domain(url: str, allowed_domains: tuple[str, ...] = ALLOWED_DOMAINS) -> str:
    """Return the host when ``url`` is on an allowed domain, else raise."""
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"}:
        raise DomainNotAllowed(f"Unsupported URL scheme for {url!r}")
    host = (parts.hostname or "").lower()
    for domain in allowed_domains:
        candidate = domain.lower()
        if host == candidate or host.endswith("." + candidate):
            return host
    raise DomainNotAllowed(
        f"Domain not allowed: {host or url!r} (allowed: {', '.join(allowed_domains)})"
    )


def parse_action(raw: str) -> LoopAction:
    """Parse the model's JSON reply into exactly one :class:`LoopAction`."""
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match is None:
            raise InvalidVisionResponse(f"Vision reply is not JSON: {raw[:200]!r}") from None
        try:
            payload = json.loads(match.group(0))
        except json.JSONDecodeError as exc:
            raise InvalidVisionResponse(f"Vision reply is not JSON: {raw[:200]!r}") from exc

    if not isinstance(payload, dict):
        raise InvalidVisionResponse("Vision reply must be a JSON object")
    action = str(payload.get("action") or "").strip().lower()
    if not action:
        raise InvalidVisionResponse("Vision reply is missing 'action'")

    selector = payload.get("selector")
    value = payload.get("text")
    return LoopAction(
        action=action,
        selector=str(selector).strip() if selector else None,
        text=str(value) if value is not None else None,
        reason=str(payload.get("reason") or ""),
    )


def is_human_intervention(action: LoopAction) -> bool:
    """True when the action or its explanation reports a blocked login."""
    if action.action in HUMAN_INTERVENTION_ACTIONS:
        return True
    haystack = f"{action.reason} {action.text or ''}".lower()
    return any(keyword in haystack for keyword in INTERVENTION_KEYWORDS)


def build_vision_prompt(
    *,
    goal: str,
    url: str,
    allowed_domains: tuple[str, ...],
    history: list[LoopAction],
    step: int,
    max_actions: int,
) -> str:
    """Prompt asking for exactly one JSON action."""
    recent = (
        "\n".join(
            f"- {item.action} selector={item.selector or '-'} text={item.text or '-'}"
            for item in history[-5:]
        )
        or "(none)"
    )
    return (
        "You control a web browser for AutoReel's Publisher agent.\n"
        f"Goal: {goal}\n"
        f"Current URL: {url}\n"
        f"Allowed domains: {', '.join(allowed_domains)}\n"
        f"Step {step} of at most {max_actions}.\n"
        f"Recent actions:\n{recent}\n\n"
        "Choose exactly ONE next action and reply with JSON only:\n"
        '{"action": "click|type|upload|goto|wait|done", '
        '"selector": "CSS selector (optional)", '
        '"text": "text to type, URL or file path (optional)", '
        '"reason": "one short sentence"}\n'
        "Rules:\n"
        "- Never leave the allowed domains.\n"
        "- If you see a CAPTCHA, 2FA/verification code, an 'unusual activity' "
        'warning or a login page, reply {"action": "human_intervention", '
        '"reason": "what you saw"} and stop. Never try to bypass it.\n'
        '- Reply {"action": "done"} when the goal is complete.'
    )


class VisionLoop:
    """Screenshot -> one vision action -> execute -> verify -> repeat."""

    def __init__(
        self,
        driver: BrowserDriver,
        vision: VisionProvider,
        *,
        screenshot_dir: str | Path,
        job_id: str = "loop",
        platform: str | None = None,
        allowed_domains: tuple[str, ...] = ALLOWED_DOMAINS,
        max_actions: int = 40,
        timeout_seconds: float = 900,
        loop_repeat_limit: int = 3,
        alert: Callable[[Alert], object] | None = None,
        clock: Callable[[], float] = time.monotonic,
        logger_: logging.Logger | None = None,
    ) -> None:
        self._driver = driver
        self._vision = vision
        self._screenshot_dir = Path(screenshot_dir)
        self._job_id = _safe_name(job_id)
        self._platform = platform
        self._allowed_domains = allowed_domains
        self._max_actions = max_actions
        self._timeout_seconds = timeout_seconds
        self._loop_repeat_limit = max(2, loop_repeat_limit)
        self._alert = alert
        self._clock = clock
        self._log = logger_ or logger

    # -- helpers -------------------------------------------------------------
    def _screenshot_path(self, label: str) -> Path:
        return self._screenshot_dir / f"{self._job_id}_{label}.png"

    def _stop_for_human(self, reason: str, result: LoopResult) -> None:
        shot = self._driver.screenshot(self._screenshot_path("human_intervention"))
        result.screenshots.append(shot)
        self._log.warning(
            "publisher_human_intervention",
            extra={"job_id": self._job_id, "platform": self._platform, "reason": reason},
        )
        if self._alert is not None:
            self._alert(
                Alert(
                    kind="human_intervention_required",
                    message=reason,
                    job_id=self._job_id,
                    platform=self._platform,
                    screenshot=shot,
                )
            )
        raise HumanInterventionRequired(reason, screenshot=shot)

    def _verify_url(self, result: LoopResult) -> None:
        url = self._driver.current_url
        try:
            ensure_allowed_domain(url, self._allowed_domains)
        except DomainNotAllowed:
            lowered = url.lower()
            if any(hint in lowered for hint in LOGIN_URL_HINTS):
                self._stop_for_human(f"Navigation to a login/verification page: {url}", result)
            raise

    def _ask_vision(self, screenshot: str, prompt: str) -> str:
        """VisionProvider.analyze is async; the publisher stack is synchronous."""
        return asyncio.run(self._vision.analyze(screenshot, prompt))

    def _execute(self, action: LoopAction) -> None:
        if action.action == "goto":
            url = action.text or action.selector
            if not url:
                raise InvalidVisionResponse("goto needs a URL in 'text'")
            ensure_allowed_domain(url, self._allowed_domains)
            self._driver.goto(url)
            return
        if action.action == "wait":
            try:
                seconds = float(action.text or action.selector or 1)
            except ValueError:
                seconds = 1.0
            self._driver.wait(max(0.0, min(seconds, _MAX_WAIT_SECONDS)))
            return
        if action.action in {"click", "type", "upload"}:
            if not action.selector:
                raise InvalidVisionResponse(f"{action.action} needs a selector")
            if not self._driver.exists(action.selector):
                raise LoopError(f"Selector not present: {action.selector!r}")
            if action.action == "click":
                self._driver.click(action.selector)
            elif action.action == "type":
                if action.text is None:
                    raise InvalidVisionResponse("type needs text")
                self._driver.type(action.selector, action.text)
            else:
                if action.text is None:
                    raise InvalidVisionResponse("upload needs a file path in text")
                self._driver.upload(action.selector, action.text)
            return
        raise InvalidVisionResponse(f"Unsupported action: {action.action!r}")

    # -- main loop -----------------------------------------------------------
    def run(self, goal: str, *, done_selector: str | None = None) -> LoopResult:
        result = LoopResult()
        started = self._clock()
        repeats: dict[tuple[str, str | None], int] = {}

        for step in range(1, self._max_actions + 1):
            if self._clock() - started > self._timeout_seconds:
                raise JobTimeout(
                    f"Vision loop exceeded {self._timeout_seconds:g}s after {step - 1} actions"
                )
            result.iterations = step

            shot = self._driver.screenshot(self._screenshot_path(f"{step:03d}"))
            result.screenshots.append(shot)
            prompt = build_vision_prompt(
                goal=goal,
                url=self._driver.current_url,
                allowed_domains=self._allowed_domains,
                history=result.actions,
                step=step,
                max_actions=self._max_actions,
            )
            action = parse_action(self._ask_vision(shot, prompt))

            if is_human_intervention(action):
                self._stop_for_human(
                    action.reason or f"Human intervention needed ({action.action})", result
                )

            if action.action not in ALLOWED_ACTIONS:
                raise InvalidVisionResponse(f"Unsupported action: {action.action!r}")

            count = repeats.get(action.key(), 0) + 1
            repeats[action.key()] = count
            if count >= self._loop_repeat_limit:
                raise LoopDetected(
                    f"Same action repeated {count} times: "
                    f"{action.action} {action.selector or ''}".strip()
                )

            if action.action == "done":
                result.done = True
                result.done_reason = action.reason or "vision model reported done"
                return result

            self._execute(action)
            self._verify_url(result)
            result.actions.append(action)
            self._log.info(
                "publisher_loop_action",
                extra={
                    "job_id": self._job_id,
                    "step": step,
                    "action": action.action,
                    "selector": action.selector,
                    "reason": action.reason,
                },
            )
            if done_selector and self._driver.exists(done_selector):
                result.done = True
                result.done_reason = f"done selector present: {done_selector}"
                return result

        raise MaxActionsExceeded(
            f"Vision loop used all {self._max_actions} actions without finishing"
        )


def _safe_name(value: str) -> str:
    """Filesystem-safe fragment for screenshot names."""
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", value)[:80] or "job"
