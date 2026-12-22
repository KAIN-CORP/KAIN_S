"""Legal/defamation check.

Heuristics (documented as such): allegations about named people without a
source are a hard fail, privacy leaks and minors are flagged for a human.
"""

from __future__ import annotations

import re

from app.context import CheckContext
from app.registry import register_check
from app.text import find_terms, sentences
from shared.schemas import CheckName, TestCheck, Verdict

ALLEGATION_TERMS: tuple[str, ...] = (
    "murder",
    "murdered",
    "murderer",
    "rapist",
    "rape",
    "raped",
    "pedophile",
    "child abuse",
    "terrorist",
    "fraud",
    "fraudster",
    "defrauded",
    "scam",
    "scammed",
    "embezzle",
    "embezzled",
    "bribe",
    "bribed",
    "corrupt",
    "convicted",
    "criminal",
    "guilty",
    "stole",
    "stolen",
    "liar",
    "cheat",
    "cheated",
    "affair",
    "sex offender",
    "trafficking",
    "abuser",
    "abused",
    "harassed",
)

PRIVACY_KEYWORDS: tuple[str, ...] = (
    "home address",
    "phone number",
    "social security",
    "passport number",
    "date of birth",
    "license plate",
    "bank account",
)

MINOR_TERMS: tuple[str, ...] = (
    "minor",
    "child",
    "children",
    "kid",
    "kids",
    "teen",
    "teenager",
    "underage",
    "schoolgirl",
    "schoolboy",
)

SEXUAL_TERMS: tuple[str, ...] = ("nude", "naked", "sexual", "porn", "escort", "sex")

_NAME_PAIR = re.compile(r"\b([A-Z][a-z]{1,20})\s+([A-Z][a-z]{1,20})\b")
_TITLED_NAME = re.compile(
    r"\b(?:Mr|Mrs|Ms|Dr|President|Senator|Judge|Officer)\.?\s+([A-Z][a-z]{1,20})\b"
)

#: Capitalized bigrams that are almost never a person's name.
_NAME_STOPWORDS = frozenset(
    {
        "The", "This", "That", "These", "Those", "New", "Our", "Your", "Their",
        "His", "Her", "Its", "In", "On", "At", "For", "And", "But", "When",
        "After", "Before", "Every", "Some", "Most", "Many", "United", "States",
        "Mr", "Mrs", "Ms", "Dr",
    }
)

#: PII patterns that are a hard fail when they appear in published content.
_PII_PATTERNS: tuple[tuple[str, str], ...] = (
    ("email address", r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    ("US social security number", r"\b\d{3}-\d{2}-\d{4}\b"),
    ("phone number", r"(?:\+\d{1,3}[\s-]?)?\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}"),
)


def _named_people(sentence: str) -> list[str]:
    names: list[str] = []
    for match in _NAME_PAIR.finditer(sentence):
        first, last = match.group(1), match.group(2)
        if first in _NAME_STOPWORDS:
            continue
        names.append(f"{first} {last}")
    for match in _TITLED_NAME.finditer(sentence):
        names.append(match.group(0))
    return names


@register_check(CheckName.LEGAL_DEFAMATION)
def check_legal_defamation(ctx: CheckContext) -> TestCheck:
    reasons: list[str] = []
    verdict = Verdict.PASS

    def fail(reason: str) -> None:
        nonlocal verdict
        reasons.append(reason)
        verdict = Verdict.FAIL

    def warn(reason: str) -> None:
        nonlocal verdict
        reasons.append(reason)
        if verdict is Verdict.PASS:
            verdict = Verdict.WARN

    text = ctx.content_text()
    has_sources = bool(ctx.sources()) or bool(re.search(r"https?://", text))

    for sentence in sentences(text):
        allegations = find_terms(sentence, ALLEGATION_TERMS)
        if not allegations:
            continue
        people = _named_people(sentence)
        joined = ", ".join(allegations)
        if people and not has_sources:
            fail(
                "Allegation about a named person without a source: "
                f"{joined} ({', '.join(people)})"
            )
        elif people:
            warn(
                "Allegation about a named person -- verify the source before publishing: "
                f"{joined} ({', '.join(people)})"
            )
        else:
            warn(f"Allegation language without a named source: {joined}")

    for label, pattern in _PII_PATTERNS:
        if re.search(pattern, text):
            fail(f"Possible private data in the content: {label}")

    privacy_terms = find_terms(text, PRIVACY_KEYWORDS)
    if privacy_terms:
        warn(f"Privacy-sensitive terms: {', '.join(privacy_terms)}")

    minor_terms = find_terms(text, MINOR_TERMS)
    if minor_terms:
        warn(f"Content involves minors ({', '.join(minor_terms)}); human review required")
        for sentence in sentences(text):
            if find_terms(sentence, MINOR_TERMS) and find_terms(sentence, SEXUAL_TERMS):
                fail("Sexualised content involving minors")
                break

    if not reasons:
        reasons.append("No defamation, privacy or minor-safety signals found")
    return TestCheck(
        name=CheckName.LEGAL_DEFAMATION,
        verdict=verdict,
        reasons=reasons,
        timestamps=[ctx.now],
    )
