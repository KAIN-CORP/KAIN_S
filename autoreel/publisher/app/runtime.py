"""Composition root: driver factory, vision provider and alerter.

Tests build a :class:`PublisherRuntime` directly with ``MockBrowserDriver`` and
``MockVision``; production builds it from settings (Playwright + configured
vision provider).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from shared.providers.base import ProviderCapability, VisionProvider
from shared.providers.mock import MockVision
from shared.providers.registry import build_provider
from shared.schemas.common import Platform

from app.alerts import Alerter
from app.browser.base import BrowserDriver, MockBrowserDriver, PlaywrightDriver
from app.config import PublisherSettings, get_publisher_settings


@dataclass
class PublisherRuntime:
    """Everything one publish run needs besides the DB and handoff storage."""

    driver_factory: Callable[[str, Platform], BrowserDriver]
    vision: VisionProvider
    alerter: Alerter = field(default_factory=Alerter)


def build_vision(settings: PublisherSettings) -> VisionProvider:
    if settings.vision_provider == "mock":
        return MockVision()
    return build_provider(
        settings.vision_provider,
        ProviderCapability.VISION,
        api_key=settings.vision_api_key,
    )


def build_driver_factory(
    settings: PublisherSettings,
) -> Callable[[str, Platform], BrowserDriver]:
    if settings.browser == "mock":
        return lambda _account, _platform: MockBrowserDriver()

    def factory(account: str, _platform: Platform) -> BrowserDriver:
        driver = PlaywrightDriver(
            account=account,
            profile_dir=settings.profiles_dir / account,
            headless=settings.headless,
        )
        return driver.start()

    return factory


def build_runtime(settings: PublisherSettings | None = None) -> PublisherRuntime:
    settings = settings or get_publisher_settings()
    return PublisherRuntime(
        driver_factory=build_driver_factory(settings),
        vision=build_vision(settings),
        alerter=Alerter(
            telegram_bot_token=settings.telegram_bot_token,
            telegram_chat_id=settings.telegram_chat_id,
            timeout=settings.alert_timeout_seconds,
        ),
    )
