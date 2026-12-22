"""Sensitive-topic vocabulary shared by scoring and verification.

One place defines which subjects need caution so the score penalty and the
``risk_notes`` written into ``brief.json`` never drift apart.
"""

from __future__ import annotations

import re

#: category -> terms. Multi-word terms are matched as substrings, single words
#: as tokens, so "scam" does not match "scampi".
SENSITIVE_CATEGORIES: dict[str, tuple[str, ...]] = {
    "medical": (
        "medical", "medicine", "disease", "diagnosis", "cancer", "vaccine",
        "virus", "drug", "dosage", "mental health", "therapy",
    ),
    "legal": (
        "lawsuit", "court", "guilty", "criminal", "arrested", "indicted",
        "defamation", "sued", "alleged", "accused",
    ),
    "violence": (
        "murder", "killed", "killing", "shooting", "war", "massacre", "assault",
        "terrorism", "violent", "death",
    ),
    "adult": ("porn", "nsfw", "explicit", "nude", "sexual"),
    "gambling": ("gambling", "casino", "betting", "lottery"),
    "financial": (
        "crypto", "bitcoin", "investment", "stock", "trading", "loan",
        "guaranteed returns", "get rich",
    ),
    "politics": ("election", "president", "senator", "political", "government"),
    "self_harm": ("suicide", "self-harm", "self harm", "eating disorder"),
    "conspiracy": ("conspiracy", "hoax", "cover-up", "coverup", "illuminati"),
}

#: Human-readable mitigation written to ``Brief.risk_notes``.
RISK_NOTES: dict[str, str] = {
    "medical": "Health topic: no diagnosis, dosage or treatment advice; cite experts and add a not-medical-advice line.",
    "legal": "Legal allegations: attribute every claim, avoid naming private individuals, and use neutral language.",
    "violence": "Violence: avoid graphic detail and victim identification; follow platform sensitive-content rules.",
    "adult": "Adult content: keep it non-explicit and age-appropriate or drop the topic.",
    "gambling": "Gambling: do not promote betting; frame responsibly or drop the topic.",
    "financial": "Financial topic: no investment advice or return promises; add a not-financial-advice line.",
    "politics": "Political topic: stay factual and neutral; expect polarised comments.",
    "self_harm": "Self-harm: do not describe methods; include support resources in the description.",
    "conspiracy": "Speculative topic: label speculation as theory and never present it as confirmed fact.",
}

#: Words that raise defamation/copyright risk. Penalty is a 0-100 contribution.
LEGAL_RISK_TERMS: dict[str, float] = {
    "accused": 15.0,
    "alleged": 10.0,
    "scam": 20.0,
    "fraud": 20.0,
    "murder": 15.0,
    "killed": 20.0,
    "lawsuit": 10.0,
    "sued": 10.0,
    "guilty": 15.0,
    "criminal": 10.0,
    "defamation": 20.0,
    "leak": 10.0,
    "exposed": 10.0,
    "secret": 5.0,
}

#: How much each sensitive category lowers the monetisation-safety component.
MONETIZATION_PENALTIES: dict[str, float] = {
    "medical": 20.0,
    "legal": 15.0,
    "violence": 30.0,
    "adult": 40.0,
    "gambling": 30.0,
    "financial": 15.0,
    "politics": 10.0,
    "self_harm": 40.0,
    "conspiracy": 20.0,
}


def matched_categories(text: str) -> list[str]:
    """Sensitive categories present in ``text``, in stable declaration order."""
    lowered = (text or "").lower()
    tokens = set(re.findall(r"[a-z0-9]+", lowered))
    matches: list[str] = []
    for category, terms in SENSITIVE_CATEGORIES.items():
        for term in terms:
            if " " in term:
                if term in lowered:
                    matches.append(category)
                    break
            elif term in tokens:
                matches.append(category)
                break
    return matches
