"""Browser abstraction for the Publisher.

Everything the flows and the vision loop need from a browser lives behind the
:class:`BrowserDriver` protocol. Two implementations ship here:

* :class:`MockBrowserDriver` -- scriptable, records every action and writes
  placeholder screenshots. Used by the hermetic test suite.
* :class:`PlaywrightDriver` -- real Chromium through a persistent profile per
  account. ``playwright`` is imported lazily inside the driver so the test
  suite never needs the package or a browser binary installed.

Profiles live in ``publisher/profiles/<account>/`` (git-ignored) and are
created by the one-time manual login (``python -m app.login``). Never log or
commit profile contents: they contain live session cookies.
"""

from __future__ import annotations

import base64
import random
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

#: Fixed fingerprint for every account. Consistency matters more than novelty:
#: a profile that suddenly changes timezone/locale looks suspicious.
VIEWPORT = {"width": 1440, "height": 900}
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
TIMEZONE = "UTC"
LOCALE = "en-US"

# A real 1x1 transparent PNG used as the mock screenshot payload.
_FAKE_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


class BrowserError(Exception):
    """Base browser failure."""


class ElementNotFound(BrowserError):
    """The selector is not present on the current page."""


class ProfileNotFound(BrowserError):
    """No logged-in profile for this account; run the one-time manual login."""


@dataclass(frozen=True, slots=True)
class RecordedAction:
    """One driver call, recorded by the mock for test assertions."""

    kind: str
    target: str
    value: str | None = None


@runtime_checkable
class BrowserDriver(Protocol):
    """Minimal browser surface used by flows and the vision loop."""

    def goto(self, url: str) -> None: ...

    def screenshot(self, path: str | Path) -> str: ...

    def click(self, selector: str) -> None: ...

    def type(self, selector: str, text: str) -> None: ...

    def upload(self, selector: str, file_path: str | Path) -> None: ...

    def wait(self, seconds: float) -> None: ...

    @property
    def current_url(self) -> str: ...

    def exists(self, selector: str) -> bool: ...


class MockBrowserDriver:
    """Scriptable in-memory driver used by tests.

    ``pages`` maps a URL to the selectors present on that page. Actions are
    validated against the current page (like a real browser would) and every
    call is recorded in ``actions`` for assertions.

    Extra scripting hooks:

    * ``navigations`` -- selector -> URL to visit after a successful click.
    * ``failures`` -- selector -> exception raised when that element is used.
    * ``add_element`` / ``remove_element`` -- change the current page live.
    """

    def __init__(
        self,
        pages: dict[str, set[str] | list[str]] | None = None,
        *,
        start_url: str = "about:blank",
    ) -> None:
        self.pages: dict[str, set[str]] = {
            url: set(selectors) for url, selectors in (pages or {}).items()
        }
        self.actions: list[RecordedAction] = []
        self.screenshots: list[str] = []
        self.waits: list[float] = []
        self.navigations: dict[str, str] = {}
        self.failures: dict[str, Exception] = {}
        self._url = start_url
        self._elements: set[str] = set(self.pages.get(start_url, set()))

    # -- scripting helpers ---------------------------------------------------
    def add_page(self, url: str, selectors: set[str] | list[str]) -> None:
        self.pages[url] = set(selectors)

    def add_element(self, selector: str) -> None:
        self._elements.add(selector)

    def remove_element(self, selector: str) -> None:
        self._elements.discard(selector)

    # -- driver surface ------------------------------------------------------
    @property
    def current_url(self) -> str:
        return self._url

    def goto(self, url: str) -> None:
        self.actions.append(RecordedAction("goto", url))
        self._url = url
        self._elements = set(self.pages.get(url, set()))

    def exists(self, selector: str) -> bool:
        return selector in self._elements

    def _require(self, selector: str) -> None:
        if selector not in self._elements:
            raise ElementNotFound(f"Selector not found on {self._url}: {selector!r}")
        failure = self.failures.get(selector)
        if failure is not None:
            raise failure

    def click(self, selector: str) -> None:
        self._require(selector)
        self.actions.append(RecordedAction("click", selector))
        if selector in self.navigations:
            self.goto(self.navigations[selector])

    def type(self, selector: str, text: str) -> None:
        self._require(selector)
        self.actions.append(RecordedAction("type", selector, text))

    def upload(self, selector: str, file_path: str | Path) -> None:
        self._require(selector)
        self.actions.append(RecordedAction("upload", selector, str(file_path)))

    def wait(self, seconds: float) -> None:
        self.waits.append(seconds)
        self.actions.append(RecordedAction("wait", "", f"{seconds:g}"))

    def screenshot(self, path: str | Path) -> str:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(_FAKE_PNG)
        self.screenshots.append(str(target))
        self.actions.append(RecordedAction("screenshot", str(target)))
        return str(target)

    def close(self) -> None:
        """Nothing to release for the mock (kept for a uniform lifecycle)."""


class PlaywrightDriver:
    """Real Chromium via a persistent profile, one per account.

    The profile directory must already exist and be logged in: run the manual
    login first (see the Publisher README). All ``playwright`` imports happen
    inside :meth:`start` so importing this module never requires the package.
    """

    def __init__(
        self,
        *,
        account: str,
        profile_dir: str | Path,
        headless: bool = True,
        viewport: dict[str, int] | None = None,
        seed: int | None = None,
    ) -> None:
        self.account = account
        self.profile_dir = Path(profile_dir)
        self.headless = headless
        self.viewport = viewport or dict(VIEWPORT)
        self._rng = random.Random(seed)
        self._playwright = None
        self._context = None
        self._page = None

    # -- lifecycle -----------------------------------------------------------
    def start(self) -> "PlaywrightDriver":
        if not self.profile_dir.is_dir():
            raise ProfileNotFound(
                f"No browser profile for account {self.account!r} at {self.profile_dir}. "
                "Run the one-time manual login first: "
                f"python -m app.login --account {self.account}"
            )
        from playwright.sync_api import sync_playwright  # lazy: tests never import it

        self._playwright = sync_playwright().start()
        self._context = self._playwright.chromium.launch_persistent_context(
            user_data_dir=str(self.profile_dir),
            headless=self.headless,
            viewport=self.viewport,
            user_agent=USER_AGENT,
            timezone_id=TIMEZONE,
            locale=LOCALE,
            args=["--disable-blink-features=AutomationControlled"],
        )
        self._page = (
            self._context.pages[0] if self._context.pages else self._context.new_page()
        )
        return self

    def close(self) -> None:
        if self._context is not None:
            self._context.close()
            self._context = None
        if self._playwright is not None:
            self._playwright.stop()
            self._playwright = None
        self._page = None

    def __enter__(self) -> "PlaywrightDriver":
        return self.start()

    def __exit__(self, *_exc_info: object) -> None:
        self.close()

    # -- human-like pacing ---------------------------------------------------
    def _human_pause(self, minimum: float = 0.4, maximum: float = 1.2) -> None:
        time.sleep(self._rng.uniform(minimum, maximum))

    def _typing_delay_ms(self) -> float:
        return self._rng.uniform(40, 120)

    def _page_or_fail(self):
        if self._page is None:
            raise BrowserError("PlaywrightDriver is not started; call start() first")
        return self._page

    # -- driver surface ------------------------------------------------------
    @property
    def current_url(self) -> str:
        return self._page_or_fail().url

    def goto(self, url: str) -> None:
        self._page_or_fail().goto(url, wait_until="domcontentloaded", timeout=60_000)
        self._human_pause()

    def exists(self, selector: str) -> bool:
        return self._page_or_fail().locator(selector).count() > 0

    def click(self, selector: str) -> None:
        self._page_or_fail().locator(selector).first.click(timeout=30_000)
        self._human_pause()

    def type(self, selector: str, text: str) -> None:
        locator = self._page_or_fail().locator(selector).first
        locator.click(timeout=30_000)
        locator.press_sequentially(text, delay=self._typing_delay_ms())
        self._human_pause(0.2, 0.6)

    def upload(self, selector: str, file_path: str | Path) -> None:
        self._page_or_fail().set_input_files(selector, str(file_path))
        self._human_pause()

    def wait(self, seconds: float) -> None:
        self._page_or_fail().wait_for_timeout(seconds * 1000)

    def screenshot(self, path: str | Path) -> str:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        self._page_or_fail().screenshot(path=str(target), full_page=False)
        return str(target)
