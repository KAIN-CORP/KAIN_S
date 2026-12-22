"""Unit tests for the job state machine."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from shared.state_machine import (
    HAPPY_PATH,
    MAX_TEST_RETRIES,
    InvalidTransition,
    JobState,
    RetryLimitExceeded,
    apply_transition,
    can_transition,
    is_terminal,
    make_idempotency_key,
    next_states,
)

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def test_happy_path_is_fully_connected() -> None:
    retry_count = 0
    for current, target in zip(HAPPY_PATH, HAPPY_PATH[1:]):
        transition = apply_transition(current, target, retry_count=retry_count, now=NOW)
        assert transition.from_state is current
        assert transition.to_state is target
        assert transition.at == NOW


def test_invalid_transition_is_rejected() -> None:
    with pytest.raises(InvalidTransition) as excinfo:
        apply_transition(JobState.IDEA, JobState.PUBLISHED)
    assert excinfo.value.current is JobState.IDEA
    assert excinfo.value.target is JobState.PUBLISHED


def test_same_state_is_not_a_transition() -> None:
    with pytest.raises(InvalidTransition):
        apply_transition(JobState.CREATING, JobState.CREATING)


def test_terminal_states_have_no_outgoing_edges() -> None:
    assert is_terminal(JobState.FAILED)
    assert is_terminal(JobState.CANCELLED)
    assert not is_terminal(JobState.PUBLISHED)
    assert next_states(JobState.FAILED) == frozenset()
    assert next_states(JobState.CANCELLED) == frozenset()


def test_failed_and_cancelled_reachable_from_active_states() -> None:
    for state in (JobState.IDEA, JobState.CREATING, JobState.TESTING, JobState.SCHEDULED):
        assert can_transition(state, JobState.FAILED)
        assert can_transition(state, JobState.CANCELLED)


def test_rejection_increments_retry_count() -> None:
    first = apply_transition(JobState.TESTING, JobState.REJECTED, retry_count=0)
    second = apply_transition(JobState.TESTING, JobState.REJECTED, retry_count=1)
    assert first.retry_count == 1
    assert second.retry_count == 2


def test_creator_retry_budget() -> None:
    # Two retries allowed after the initial attempt.
    allowed = apply_transition(JobState.REJECTED, JobState.CREATING, retry_count=MAX_TEST_RETRIES)
    assert allowed.to_state is JobState.CREATING

    with pytest.raises(RetryLimitExceeded) as excinfo:
        apply_transition(JobState.REJECTED, JobState.CREATING, retry_count=MAX_TEST_RETRIES + 1)
    assert excinfo.value.retry_count == MAX_TEST_RETRIES + 1


def test_retry_exhausted_job_can_still_go_to_human_review() -> None:
    transition = apply_transition(JobState.REJECTED, JobState.NEEDS_REVIEW, retry_count=3)
    assert transition.to_state is JobState.NEEDS_REVIEW


def test_can_transition_reflects_retry_limit() -> None:
    assert can_transition(JobState.REJECTED, JobState.CREATING, retry_count=2)
    assert not can_transition(JobState.REJECTED, JobState.CREATING, retry_count=3)


def test_audit_details_are_json_ready() -> None:
    transition = apply_transition(
        JobState.TESTING,
        JobState.REJECTED,
        retry_count=0,
        actor="tester",
        reason="unsupported claim",
        now=NOW,
    )
    details = transition.as_audit_details()
    assert details == {
        "from_state": "TESTING",
        "to_state": "REJECTED",
        "at": NOW.isoformat(),
        "actor": "tester",
        "reason": "unsupported claim",
        "retry_count": 1,
    }


def test_idempotency_key_is_deterministic_and_part_sensitive() -> None:
    first = make_idempotency_key("publish", "job-1", "youtube")
    second = make_idempotency_key("publish", "job-1", "youtube")
    other = make_idempotency_key("publish", "job-1", "instagram")
    assert first == second
    assert first != other
    assert len(first) == 64


def test_idempotency_key_requires_parts() -> None:
    with pytest.raises(ValueError):
        make_idempotency_key()
