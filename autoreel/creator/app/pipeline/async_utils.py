"""Helpers for calling async provider interfaces from sync pipeline code.

Providers implement async methods (they are shared with the async FastAPI
side). Pipeline stages and Celery tasks are synchronous, so they run the
coroutine to completion. FastAPI endpoints that call the pipeline are declared
``def`` (threadpool), so no event loop is running in the calling thread.
"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import Any, TypeVar

T = TypeVar("T")


def run_async(coro: Coroutine[Any, Any, T]) -> T:
    """Run a provider coroutine and return its result."""
    return asyncio.run(coro)
