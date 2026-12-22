"""DEDUPE: token-frequency cosine similarity and threshold behaviour."""

from __future__ import annotations

import pytest

from app.dedupe import (
    cosine_similarity,
    find_duplicate,
    similarity,
    term_frequency,
)
from app.text import tokenize


def test_tokenize_drops_stopwords_and_short_tokens() -> None:
    assert tokenize("The Lost Colony of Roanoke") == ["lost", "colony", "roanoke"]
    assert tokenize("a I x") == []


def test_term_frequency_counts() -> None:
    assert term_frequency(["lost", "lost", "colony"]) == {"lost": 2, "colony": 1}


def test_cosine_identical_is_one() -> None:
    assert cosine_similarity(["lost", "colony"], ["lost", "colony"]) == pytest.approx(1.0)


def test_cosine_disjoint_is_zero() -> None:
    assert cosine_similarity(["lost", "colony"], ["deep", "sea"]) == 0.0


def test_cosine_empty_is_zero() -> None:
    assert cosine_similarity([], ["lost"]) == 0.0
    assert cosine_similarity({}, {}) == 0.0


def test_similarity_ignores_word_order_and_stopwords() -> None:
    assert similarity("the lost colony of Roanoke", "Roanoke lost colony") == pytest.approx(1.0)


def test_find_duplicate_above_threshold() -> None:
    match = find_duplicate(
        "Lost Colony of Roanoke",
        ["Roanoke lost colony", "Deep sea creatures"],
        threshold=0.85,
    )
    assert match is not None
    assert match.topic == "Roanoke lost colony"
    assert match.similarity >= 0.85


def test_find_duplicate_below_threshold_returns_none() -> None:
    assert find_duplicate("Lost Colony", ["Deep sea creatures"], threshold=0.85) is None


def test_threshold_is_configurable() -> None:
    topic = "Roanoke mystery"
    prior = ["Roanoke expedition"]
    strict = find_duplicate(topic, prior, threshold=0.99)
    loose = find_duplicate(topic, prior, threshold=0.3)
    assert strict is None
    assert loose is not None


def test_invalid_threshold_rejected() -> None:
    with pytest.raises(ValueError):
        find_duplicate("topic", ["prior"], threshold=1.5)
