"""Pluggable check registry.

Adding a check is one module plus a decorator::

    @register_check(CheckName.METADATA)
    def check_metadata(ctx: CheckContext) -> TestCheck: ...

``run_checks`` executes them in the contract's canonical order and turns a
crashing check into a ``fail`` instead of taking the gate down.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable

from app.context import CheckContext
from shared.schemas import CheckName, TestCheck, Verdict

logger = logging.getLogger(__name__)

CheckFn = Callable[[CheckContext], TestCheck]

_REGISTRY: dict[CheckName, CheckFn] = {}

#: Canonical execution order = the order declared by the shared contract.
CHECK_ORDER: tuple[CheckName, ...] = tuple(CheckName)


def register_check(name: CheckName) -> Callable[[CheckFn], CheckFn]:
    """Decorator registering one check implementation."""

    def decorator(fn: CheckFn) -> CheckFn:
        _REGISTRY[CheckName(name)] = fn
        return fn

    return decorator


def registered_checks() -> dict[CheckName, CheckFn]:
    """Snapshot of the registry (used by tests and docs)."""
    return dict(_REGISTRY)


def run_checks(
    ctx: CheckContext, only: Iterable[CheckName] | None = None
) -> list[TestCheck]:
    """Run every requested check (all eight by default) in canonical order."""
    if only is None:
        selected = list(CHECK_ORDER)
    else:
        wanted = {CheckName(name) for name in only}
        selected = [name for name in CHECK_ORDER if name in wanted]

    results: list[TestCheck] = []
    for name in selected:
        fn = _REGISTRY.get(name)
        if fn is None:
            results.append(
                TestCheck(
                    name=name,
                    verdict=Verdict.FAIL,
                    reasons=[f"No check registered for {name.value}"],
                    timestamps=[ctx.now],
                )
            )
            continue
        try:
            results.append(fn(ctx))
        except Exception as exc:  # a broken check must never take the gate down
            logger.exception(
                "check_crashed",
                extra={"job_id": str(ctx.job_id), "check": name.value},
            )
            results.append(
                TestCheck(
                    name=name,
                    verdict=Verdict.FAIL,
                    reasons=[f"Check crashed: {type(exc).__name__}: {exc}"],
                    timestamps=[ctx.now],
                )
            )
    return results
