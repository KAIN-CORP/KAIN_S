"""Provider fallback: try the primary adapter, then the configured fallback."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import TypeVar

from shared.providers.base import Provider, ProviderError

logger = logging.getLogger(__name__)

T = TypeVar("T")


async def call_with_fallback(
    primary: Provider,
    fallback: Provider | None,
    operation: Callable[[Provider], Awaitable[T]],
) -> T:
    """Run ``operation`` on the primary provider, falling back on provider errors.

    Only :class:`ProviderError` triggers the fallback; programming errors and
    validation failures are raised unchanged.

    Raises:
        ProviderError: The primary failed and there is no fallback, or both failed.
    """
    try:
        return await operation(primary)
    except ProviderError as exc:
        if fallback is None:
            raise
        logger.warning(
            "provider.fallback",
            extra={
                "primary": primary.name,
                "fallback": fallback.name,
                "error": type(exc).__name__,
            },
        )
        return await operation(fallback)
