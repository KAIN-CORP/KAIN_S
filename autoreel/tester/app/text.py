"""Deterministic text helpers shared by the checks (no external services)."""

from __future__ import annotations

import re
from collections.abc import Iterable

_WORD_RE = re.compile(r"[a-z0-9']+")

#: Common English words removed before similarity comparisons so two scripts
#: are not judged similar just because they share filler.
STOPWORDS = frozenset(
    {
        "a", "about", "after", "again", "all", "also", "am", "an", "and", "any",
        "are", "as", "at", "be", "because", "been", "before", "being", "but",
        "by", "can", "could", "did", "do", "does", "each", "even", "for",
        "from", "get", "got", "had", "has", "have", "he", "her", "here",
        "him", "his", "how", "i", "if", "in", "into", "is", "it", "its",
        "just", "like", "made", "make", "many", "may", "me", "might", "more",
        "most", "my", "no", "not", "now", "of", "on", "one", "only", "or",
        "other", "our", "out", "over", "own", "said", "same", "she", "should",
        "so", "some", "still", "such", "than", "that", "the", "their", "them",
        "then", "there", "these", "they", "this", "those", "through", "to",
        "too", "under", "up", "us", "very", "was", "we", "were", "what",
        "when", "where", "which", "while", "who", "why", "will", "with",
        "would", "you", "your",
    }
)


def normalize(text: str) -> str:
    """Lowercase words joined by single spaces (punctuation dropped)."""
    return " ".join(_WORD_RE.findall(text.lower()))


def tokens(text: str, *, min_length: int = 3, drop_stopwords: bool = True) -> set[str]:
    """Lowercase word set used for Jaccard/overlap comparisons."""
    words = _WORD_RE.findall(text.lower())
    return {
        word
        for word in words
        if len(word) >= min_length and (not drop_stopwords or word not in STOPWORDS)
    }


def jaccard(a: Iterable[str] | str, b: Iterable[str] | str) -> float:
    """Jaccard similarity between two token sets (0.0 - 1.0)."""
    set_a = tokens(a) if isinstance(a, str) else set(a)
    set_b = tokens(b) if isinstance(b, str) else set(b)
    if not set_a and not set_b:
        return 1.0
    if not set_a or not set_b:
        return 0.0
    return len(set_a & set_b) / len(set_a | set_b)


def overlap_ratio(needle: str, haystack: str) -> float:
    """Share of ``needle`` tokens that also occur in ``haystack``."""
    needle_tokens = tokens(needle)
    if not needle_tokens:
        return 1.0
    return len(needle_tokens & tokens(haystack)) / len(needle_tokens)


def find_terms(text: str, terms: Iterable[str]) -> list[str]:
    """Whole-word, case-insensitive matches of ``terms`` in ``text``."""
    lowered = text.lower()
    found: list[str] = []
    for term in terms:
        pattern = r"\b" + re.escape(term.lower()) + r"\b"
        if re.search(pattern, lowered):
            found.append(term)
    return found


def sentences(text: str) -> list[str]:
    """Split on sentence punctuation and newlines."""
    return [part.strip() for part in re.split(r"(?<=[.!?])\s+|\n+", text) if part.strip()]


def quoted_spans(text: str) -> list[str]:
    """Text inside straight or curly double quotes."""
    return [
        match.group(1)
        for match in re.finditer(r"[\"\u201c](.+?)[\"\u201d]", text, flags=re.DOTALL)
    ]


def word_count(text: str) -> int:
    """Number of words (punctuation excluded)."""
    return len(_WORD_RE.findall(text.lower()))
