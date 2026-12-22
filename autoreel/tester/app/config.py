"""Tester-specific configuration: thresholds, blocklists and review policy.

Shared service settings (database, Redis, storage, JWT) live in
:mod:`shared.config`; this module only holds knobs that belong to the QA gate.
Every value has a conservative default so tests and local runs need no
environment at all.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class TesterSettings:
    """Knobs for the checks and the decision engine."""

    # --- originality -----------------------------------------------------
    originality_warn_threshold: float = 0.30
    originality_fail_threshold: float = 0.50
    originality_recent_videos: int = 20
    topic_similarity_warn: float = 0.80

    # --- copyright -------------------------------------------------------
    quote_warn_ratio: float = 0.15
    quote_fail_ratio: float = 0.30
    quote_warn_length: int = 400

    # --- metadata --------------------------------------------------------
    title_warn_length: int = 70
    max_hashtags: int = 15

    # --- platform policy -------------------------------------------------
    #: Extra banned words (lowercase) on top of the built-in category lists.
    extra_blocked_words: tuple[str, ...] = ()

    # --- decision engine -------------------------------------------------
    #: Auto-approving warnings removes the human from the loop, so it is OFF
    #: by default. ``decide.AUTO_APPROVE_WARNS`` documents the same default.
    auto_approve_warns: bool = False
    #: Sensitive topics (brief/manifest risk notes) always go to a human.
    sensitive_topics_require_review: bool = True

    # --- media probing ---------------------------------------------------
    probe_timeout_seconds: float = 15.0

    @classmethod
    def from_env(cls) -> "TesterSettings":
        """Read the optional tester-specific environment variables."""
        raw_words = os.environ.get("TESTER_EXTRA_BLOCKED_WORDS", "")
        words = tuple(word.strip().lower() for word in raw_words.split(",") if word.strip())
        auto_approve = os.environ.get("TESTER_AUTO_APPROVE_WARNS", "false").strip().lower()
        return cls(
            extra_blocked_words=words,
            auto_approve_warns=auto_approve in {"1", "true", "yes", "on"},
        )
