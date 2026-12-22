"""VERIFY: the two-independent-domains rule, downgrades, drops and risk notes."""

from __future__ import annotations

from shared.schemas import ClaimConfidence

from app.sources.base import RawItem
from app.verify import (
    candidate_claims,
    domain_of,
    fallback_fact,
    is_http_url,
    risk_notes,
    verify_claims,
)

TOPIC = "Roanoke colony"


def item(title: str, url: str, summary: str = "") -> RawItem:
    return RawItem(title=title, url=url, source="mock", summary=summary)


def test_domain_extraction() -> None:
    assert domain_of("https://www.Example.COM/path") == "example.com"
    assert domain_of("http://sub.example.org/a") == "sub.example.org"
    assert domain_of("not a url") == ""


def test_http_url_check() -> None:
    assert is_http_url("https://example.com/a")
    assert not is_http_url("ftp://example.com/a")
    assert not is_http_url("example.com/a")
    assert not is_http_url("")


def test_two_distinct_domains_confirm() -> None:
    items = [
        item("Drought evidence at Roanoke colony site", "https://news.example.com/a"),
        item("Drought evidence found in Roanoke colony records", "https://history.example.org/b"),
    ]
    facts = verify_claims(candidate_claims(TOPIC, items))
    confirmed = [fact for fact in facts if fact.confidence is ClaimConfidence.CONFIRMED]
    assert confirmed
    assert len({domain_of(str(url)) for url in confirmed[0].sources}) >= 2


def test_same_domain_is_not_independent() -> None:
    items = [
        item("Drought evidence at Roanoke colony site", "https://news.example.com/a"),
        item("Drought evidence found in Roanoke colony records", "https://news.example.com/b"),
    ]
    facts = verify_claims(candidate_claims(TOPIC, items))
    assert facts
    assert all(fact.confidence is ClaimConfidence.UNCONFIRMED for fact in facts)
    assert facts[0].claim.startswith("Alleged")


def test_claim_without_sources_is_dropped() -> None:
    items = [item("Drought evidence at Roanoke colony site", "")]
    assert candidate_claims(TOPIC, items) == []
    assert verify_claims(candidate_claims(TOPIC, items)) == []


def test_fallback_fact_is_unconfirmed() -> None:
    fact = fallback_fact(TOPIC, [item("Something", "https://example.com/a")])
    assert fact.confidence is ClaimConfidence.UNCONFIRMED
    assert fact.claim.startswith("Theory:")
    assert len(fact.sources) == 1


def test_claims_are_summaries_not_copied_titles() -> None:
    title = "Drought evidence at Roanoke colony site points to a much earlier collapse"
    items = [item(title, "https://news.example.com/a")]
    claims = candidate_claims(TOPIC, items)
    assert claims
    assert title not in claims[0].claim
    # The claim is built from our own template plus distinctive keywords.
    assert claims[0].claim.startswith(f"Coverage of {TOPIC}")


def test_min_domains_cannot_go_below_two() -> None:
    items = [
        item("Drought evidence at Roanoke colony site", "https://news.example.com/a"),
        item("Drought evidence found in Roanoke colony records", "https://news.example.com/b"),
    ]
    facts = verify_claims(candidate_claims(TOPIC, items), min_domains=1)
    assert all(fact.confidence is ClaimConfidence.UNCONFIRMED for fact in facts)


def test_risk_notes_for_sensitive_topics() -> None:
    notes = risk_notes("Medical mystery", [item("Cancer diagnosis vaccine", "https://example.com/a")])
    assert any("Health topic" in note for note in notes)

    notes = risk_notes("Court case", [item("Alleged fraud lawsuit", "https://example.com/b")])
    assert any("Legal allegations" in note for note in notes)


def test_no_risk_notes_for_plain_topics() -> None:
    assert risk_notes("Lighthouse history", [item("The old lighthouse keeper", "https://example.com/a")]) == []
