"""VERIFY: cross-check claims against independent source domains.

Rules enforced here:

- A :class:`KeyFact` is ``CONFIRMED`` only when its sources span **two or more
  distinct domains** (``min_domains`` is configurable, never below 2 for the
  contract). Same-domain duplicates do not count as independence.
- A one-source claim is downgraded to ``UNCONFIRMED`` and explicitly written as
  an alleged/single-source theory.
- A claim with no usable source URL is dropped.
- Claim text is generated from topic + distinctive title tokens in our own
  words -- source sentences are never copied into the brief.
- Sensitive subjects get mitigation notes in ``Brief.risk_notes``.
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlparse

from pydantic import ValidationError

from shared.schemas import ClaimConfidence, KeyFact

from app.keywords import RISK_NOTES, matched_categories
from app.sources.base import RawItem
from app.text import jaccard, token_set, tokenize


def domain_of(url: str) -> str:
    """Registrable-ish host for independence checks (``www.`` stripped)."""
    host = (urlparse(url).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def is_http_url(url: str) -> bool:
    parsed = urlparse(url or "")
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


@dataclass(frozen=True, slots=True)
class ClaimCandidate:
    """A claim and every source URL that appears to support it."""

    claim: str
    sources: tuple[str, ...]

    @property
    def domains(self) -> set[str]:
        return {domain_of(url) for url in self.sources if is_http_url(url)}


def candidate_claims(
    topic: str,
    items: list[RawItem],
    *,
    max_claims: int = 6,
) -> list[ClaimCandidate]:
    """Build claim candidates from items, cross-checking their neighbours.

    For every item we summarise its distinctive tokens into a claim in our own
    words; another item corroborates it when they share at least two tokens
    (or their token sets overlap strongly).
    """
    topic_tokens = token_set(topic)
    token_sets = [token_set(item.text()) for item in items]
    claims: dict[str, list[str]] = {}

    for index, item in enumerate(items):
        if not is_http_url(item.url):
            continue
        facet_tokens = [token for token in tokenize(item.title) if token not in topic_tokens][:4]
        facet = " ".join(facet_tokens) or "general coverage"
        claim = f"Coverage of {topic} highlights {facet}"
        urls = [item.url]
        for other_index, other in enumerate(items):
            if other_index == index or not is_http_url(other.url):
                continue
            shared = token_sets[index] & token_sets[other_index]
            if len(shared) >= 2 or jaccard(token_sets[index], token_sets[other_index]) >= 0.2:
                urls.append(other.url)
        merged = claims.setdefault(claim, [])
        for url in urls:
            if url not in merged:
                merged.append(url)

    candidates = [
        ClaimCandidate(claim=claim, sources=tuple(urls)) for claim, urls in claims.items()
    ]
    candidates.sort(key=lambda candidate: (len(candidate.domains), len(candidate.sources)), reverse=True)
    return candidates[:max_claims]


def _safe_fact(claim: str, urls: list[str], confidence: ClaimConfidence) -> KeyFact | None:
    try:
        return KeyFact(claim=claim, sources=urls, confidence=confidence)
    except ValidationError:
        return None


def verify_claims(
    candidates: list[ClaimCandidate],
    *,
    min_domains: int = 2,
    max_facts: int = 5,
) -> list[KeyFact]:
    """Apply the independence rule and return contract-valid key facts."""
    min_domains = max(2, min_domains)
    facts: list[KeyFact] = []
    for candidate in candidates:
        urls = [url for url in candidate.sources if is_http_url(url)]
        domains = {domain_of(url) for url in urls}
        if len(domains) >= min_domains:
            fact = _safe_fact(candidate.claim, urls[:5], ClaimConfidence.CONFIRMED)
        elif urls:
            fact = _safe_fact(
                f"Alleged (single-source theory): {candidate.claim}",
                urls[:2],
                ClaimConfidence.UNCONFIRMED,
            )
        else:
            fact = None  # no source -> dropped
        if fact is not None:
            facts.append(fact)
        if len(facts) >= max_facts:
            break
    return facts


def fallback_fact(topic: str, items: list[RawItem]) -> KeyFact:
    """Guarantee Brief's ``min_length=1`` with an honest unconfirmed theory."""
    urls = [item.url for item in items if is_http_url(item.url)][:1]
    return KeyFact(
        claim=f"Theory: {topic} has not been confirmed by independent sources yet",
        sources=urls,
        confidence=ClaimConfidence.UNCONFIRMED,
    )


def risk_notes(topic: str, items: list[RawItem]) -> list[str]:
    """Mitigation notes for sensitive subjects, in stable category order."""
    text = " ".join([topic, *(item.text() for item in items)])
    notes: list[str] = []
    for category in matched_categories(text):
        note = RISK_NOTES.get(category)
        if note and note not in notes:
            notes.append(note)
    return notes
