"""Small text helpers shared by scoring, dedupe, verification and briefing."""

from __future__ import annotations

import re

#: Function words carry no topical signal for similarity or claim extraction.
STOPWORDS: frozenset[str] = frozenset(
    {
        "a", "about", "after", "again", "against", "all", "also", "am", "an", "and",
        "any", "are", "as", "at", "be", "because", "been", "before", "being", "below",
        "between", "both", "but", "by", "can", "could", "did", "do", "does", "doing",
        "down", "during", "each", "few", "for", "from", "further", "had", "has",
        "have", "having", "he", "her", "here", "hers", "herself", "him", "himself",
        "his", "how", "i", "if", "in", "into", "is", "it", "its", "itself", "just",
        "me", "more", "most", "my", "myself", "no", "nor", "not", "now", "of", "off",
        "on", "once", "only", "or", "other", "our", "ours", "ourselves", "out",
        "over", "own", "same", "she", "should", "so", "some", "such", "than",
        "that", "the", "their", "theirs", "them", "themselves", "then", "there",
        "these", "they", "this", "those", "through", "to", "too", "under", "until",
        "up", "very", "was", "we", "were", "what", "when", "where", "which",
        "while", "who", "whom", "why", "will", "with", "would", "you", "your",
        "yours", "yourself", "yourselves", "via", "per", "new", "says", "said",
    }
)

_WORD_RE = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    """Lowercase alphanumeric tokens without stopwords or single characters."""
    return [
        token
        for token in _WORD_RE.findall((text or "").lower())
        if token not in STOPWORDS and len(token) > 1
    ]


def token_set(text: str) -> set[str]:
    """Set form of :func:`tokenize`."""
    return set(tokenize(text))


def jaccard(left: set[str], right: set[str]) -> float:
    """Token-set overlap in ``[0, 1]``; empty sets have no overlap."""
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    """Constrain ``value`` to ``[low, high]``."""
    return max(low, min(high, value))


def normalize_topic(title: str, *, max_length: int = 500) -> str:
    """Collapse whitespace, trim quotes and enforce the Brief topic limit."""
    topic = re.sub(r"\s+", " ", (title or "")).strip().strip("\"'")
    return topic[:max_length]
