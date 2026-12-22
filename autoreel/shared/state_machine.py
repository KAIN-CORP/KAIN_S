"""Job lifecycle state machine -- the single source of truth.

Every job in AutoReel moves through :class:`JobState`. Only transitions listed
in :data:`ALLOWED_TRANSITIONS` are legal. Services must call
:func:`apply_transition` instead of assigning ``jobs.status`` directly; the
resulting :class:`Transition` record is persisted to ``audit_log``.

Happy path::

    IDEA -> BRIEFED -> CREATING -> CREATED -> TESTING -> APPROVED
         -> SCHEDULED -> PUBLISHING -> PUBLISHED -> TRACKING

A failed test sends the job back to the Creator::

    TESTING -> REJECTED -> CREATING   (at most 2 retries)
    TESTING -> NEEDS_REVIEW          (human decides)
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, Mapping

MAX_TEST_RETRIES = 2


class JobState(StrEnum):
    """Lifecycle states persisted in ``jobs.status``."""

    IDEA = "IDEA"
    BRIEFED = "BRIEFED"
    CREATING = "CREATING"
    CREATED = "CREATED"
    TESTING = "TESTING"
    REJECTED = "REJECTED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    APPROVED = "APPROVED"
    SCHEDULED = "SCHEDULED"
    PUBLISHING = "PUBLISHING"
    PUBLISHED = "PUBLISHED"
    TRACKING = "TRACKING"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class PipelineStage(StrEnum):
    """The agent currently responsible for a job."""

    GATHERER = "gatherer"
    CREATOR = "creator"
    TESTER = "tester"
    PUBLISHER = "publisher"


ALLOWED_TRANSITIONS: Mapping[JobState, frozenset[JobState]] = {
    JobState.IDEA: frozenset({JobState.BRIEFED, JobState.FAILED, JobState.CANCELLED}),
    JobState.BRIEFED: frozenset({JobState.CREATING, JobState.FAILED, JobState.CANCELLED}),
    JobState.CREATING: frozenset({JobState.CREATED, JobState.FAILED, JobState.CANCELLED}),
    JobState.CREATED: frozenset({JobState.TESTING, JobState.FAILED, JobState.CANCELLED}),
    JobState.TESTING: frozenset(
        {JobState.REJECTED, JobState.NEEDS_REVIEW, JobState.APPROVED, JobState.FAILED, JobState.CANCELLED}
    ),
    JobState.REJECTED: frozenset(
        {JobState.CREATING, JobState.NEEDS_REVIEW, JobState.FAILED, JobState.CANCELLED}
    ),
    JobState.NEEDS_REVIEW: frozenset(
        {JobState.APPROVED, JobState.REJECTED, JobState.FAILED, JobState.CANCELLED}
    ),
    JobState.APPROVED: frozenset({JobState.SCHEDULED, JobState.FAILED, JobState.CANCELLED}),
    JobState.SCHEDULED: frozenset({JobState.PUBLISHING, JobState.FAILED, JobState.CANCELLED}),
    JobState.PUBLISHING: frozenset({JobState.PUBLISHED, JobState.FAILED}),
    JobState.PUBLISHED: frozenset({JobState.TRACKING}),
    JobState.TRACKING: frozenset(),
    JobState.FAILED: frozenset(),
    JobState.CANCELLED: frozenset(),
}

#: Which agent owns a job in each non-terminal state (used by the dashboard).
STAGE_BY_STATE: Mapping[JobState, PipelineStage] = {
    JobState.IDEA: PipelineStage.GATHERER,
    JobState.BRIEFED: PipelineStage.GATHERER,
    JobState.CREATING: PipelineStage.CREATOR,
    JobState.CREATED: PipelineStage.CREATOR,
    JobState.REJECTED: PipelineStage.CREATOR,
    JobState.TESTING: PipelineStage.TESTER,
    JobState.NEEDS_REVIEW: PipelineStage.TESTER,
    JobState.APPROVED: PipelineStage.TESTER,
    JobState.SCHEDULED: PipelineStage.PUBLISHER,
    JobState.PUBLISHING: PipelineStage.PUBLISHER,
    JobState.PUBLISHED: PipelineStage.PUBLISHER,
    JobState.TRACKING: PipelineStage.PUBLISHER,
}

#: The expected happy path, useful for documentation and tests.
HAPPY_PATH: tuple[JobState, ...] = (
    JobState.IDEA,
    JobState.BRIEFED,
    JobState.CREATING,
    JobState.CREATED,
    JobState.TESTING,
    JobState.APPROVED,
    JobState.SCHEDULED,
    JobState.PUBLISHING,
    JobState.PUBLISHED,
    JobState.TRACKING,
)


class TransitionError(Exception):
    """Base class for illegal state changes."""


class InvalidTransition(TransitionError):
    """Raised when a transition is not present in ``ALLOWED_TRANSITIONS``."""

    def __init__(self, current: JobState, target: JobState) -> None:
        self.current = current
        self.target = target
        super().__init__(f"Cannot transition job from {current} to {target}")


class RetryLimitExceeded(TransitionError):
    """Raised when a rejected job has already used its Creator retries."""

    def __init__(self, retry_count: int, limit: int = MAX_TEST_RETRIES) -> None:
        self.retry_count = retry_count
        self.limit = limit
        super().__init__(
            f"Creator retry limit reached ({retry_count}/{limit}); send the job to human review"
        )


@dataclass(frozen=True, slots=True)
class Transition:
    """Immutable record of one validated state change."""

    from_state: JobState
    to_state: JobState
    at: datetime
    actor: str = "orchestrator"
    reason: str | None = None
    retry_count: int = 0

    def as_audit_details(self) -> dict[str, Any]:
        """JSON-serializable details stored in ``audit_log.details``."""
        return {
            "from_state": self.from_state.value,
            "to_state": self.to_state.value,
            "at": self.at.isoformat(),
            "actor": self.actor,
            "reason": self.reason,
            "retry_count": self.retry_count,
        }


def is_terminal(state: JobState) -> bool:
    """True for the terminal states defined by the product spec."""
    return JobState(state) in {JobState.FAILED, JobState.CANCELLED}


def can_transition(current: JobState, target: JobState, retry_count: int = 0) -> bool:
    """Return whether ``current -> target`` is legal right now."""
    try:
        apply_transition(current, target, retry_count=retry_count)
    except TransitionError:
        return False
    return True


def next_states(current: JobState, retry_count: int = 0) -> frozenset[JobState]:
    """All legal next states from ``current``."""
    return frozenset(
        target
        for target in ALLOWED_TRANSITIONS[JobState(current)]
        if can_transition(current, target, retry_count=retry_count)
    )


def apply_transition(
    current: JobState,
    target: JobState,
    *,
    retry_count: int = 0,
    actor: str = "orchestrator",
    reason: str | None = None,
    now: datetime | None = None,
) -> Transition:
    """Validate and describe a state change.

    Args:
        current: Current persisted state.
        target: Desired state.
        retry_count: Number of Creator retries already consumed.
        actor: Who requested the change (user id, agent name, "orchestrator").
        reason: Human-readable explanation stored in the audit log.
        now: Injectable clock for deterministic tests.

    Returns:
        The validated :class:`Transition`, including the updated retry count.

    Raises:
        InvalidTransition: The edge is not allowed.
        RetryLimitExceeded: ``REJECTED -> CREATING`` after the retry budget.
    """
    current = JobState(current)
    target = JobState(target)
    at = now or datetime.now(timezone.utc)

    if current == target:
        raise InvalidTransition(current, target)
    if target not in ALLOWED_TRANSITIONS[current]:
        raise InvalidTransition(current, target)

    new_retry_count = retry_count
    if current is JobState.TESTING and target is JobState.REJECTED:
        new_retry_count = retry_count + 1
    if current is JobState.REJECTED and target is JobState.CREATING and retry_count > MAX_TEST_RETRIES:
        raise RetryLimitExceeded(retry_count)

    return Transition(
        from_state=current,
        to_state=target,
        at=at,
        actor=actor,
        reason=reason,
        retry_count=new_retry_count,
    )


def make_idempotency_key(*parts: object) -> str:
    """Deterministic key used to prevent double-processing and double-posting.

    Example: ``make_idempotency_key("publish", job_id, "youtube")``.
    """
    if not parts:
        raise ValueError("At least one part is required")
    payload = "|".join(str(part) for part in parts)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
