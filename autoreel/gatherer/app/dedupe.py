"""DEDUPE: cosine similarity over token-frequency vectors.

Short topics work well with unigram term frequency: "lost colony roanoke" and
"the lost colony of Roanoke" are near-identical vectors. The threshold is
configurable (default 0.85).

Scaling note: pgvector ANN would move this into PostgreSQL, but the shared
schema is owned by another phase boundary, so this release does an in-process
comparison against a bounded window of recent topics (documented in README).
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.text import tokenize

Vector = Mapping[str, float]


@dataclass(frozen=True, slots=True)
class DuplicateMatch:
    """The closest prior topic and its similarity."""

    topic: str
    similarity: float


def term_frequency(tokens: Sequence[str]) -> dict[str, int]:
    """Raw term counts (cosine is scale-invariant, so no normalisation needed)."""
    return dict(Counter(tokens))


def _as_vector(value: Sequence[str] | Vector) -> Vector:
    if isinstance(value, Mapping):
        return value
    return term_frequency(value)


def cosine_similarity(left: Sequence[str] | Vector, right: Sequence[str] | Vector) -> float:
    """Cosine similarity in ``[0, 1]`` for non-negative term-frequency vectors."""
    vector_left = _as_vector(left)
    vector_right = _as_vector(right)
    if not vector_left or not vector_right:
        return 0.0
    dot = sum(count * vector_right.get(term, 0) for term, count in vector_left.items())
    norm_left = math.sqrt(sum(count * count for count in vector_left.values()))
    norm_right = math.sqrt(sum(count * count for count in vector_right.values()))
    if norm_left == 0 or norm_right == 0:
        return 0.0
    return dot / (norm_left * norm_right)


def similarity(left_text: str, right_text: str) -> float:
    """Cosine similarity between two texts' token-frequency vectors."""
    return cosine_similarity(tokenize(left_text), tokenize(right_text))


def find_duplicate(
    topic: str,
    prior_topics: Sequence[str],
    *,
    threshold: float = 0.85,
) -> DuplicateMatch | None:
    """Return the most similar prior topic at or above ``threshold``."""
    if not 0.0 <= threshold <= 1.0:
        raise ValueError("threshold must be between 0 and 1")
    best: DuplicateMatch | None = None
    for prior in prior_topics:
        score = similarity(topic, prior)
        if score >= threshold and (best is None or score > best.similarity):
            best = DuplicateMatch(topic=prior, similarity=round(score, 4))
    return best
