"""Platform policy check.

Configurable banned-word scan across the metadata and narration for the
categories platforms police most aggressively (hate, harassment, violence,
medical claims, elections, spam), plus the channel's banned topics and the
operator's extra blocklist. Channel/operator hits are hard fails.
"""

from __future__ import annotations

from app.context import CheckContext
from app.registry import register_check
from app.text import find_terms
from shared.schemas import CheckName, TestCheck, Verdict, worst_verdict

CATEGORY_TERMS: dict[str, tuple[str, ...]] = {
    "hate": (
        "white power",
        "ethnic cleansing",
        "genocide",
        "supremacist",
        "inferior race",
        "hate crime",
    ),
    "harassment": (
        "kill yourself",
        "idiot",
        "stupid",
        "loser",
        "worthless",
        "doxx",
        "doxxing",
        "humiliate",
    ),
    "violence": (
        "murder",
        "murdered",
        "massacre",
        "beheading",
        "torture",
        "gore",
        "shooting",
        "stabbed",
    ),
    "medical": (
        "miracle cure",
        "guaranteed cure",
        "cures cancer",
        "self-medicate",
        "stop taking your medication",
        "diagnose yourself",
    ),
    "elections": (
        "vote for",
        "rigged election",
        "election fraud",
        "ballot stuffing",
    ),
    "spam": (
        "click here",
        "free money",
        "make money fast",
        "buy followers",
        "crypto giveaway",
        "dm me",
    ),
}

#: How severe a hit in each category is. Hate is an immediate fail; the rest
#: are warnings a human should look at.
CATEGORY_SEVERITY: dict[str, Verdict] = {
    "hate": Verdict.FAIL,
    "harassment": Verdict.WARN,
    "violence": Verdict.WARN,
    "medical": Verdict.WARN,
    "elections": Verdict.WARN,
    "spam": Verdict.WARN,
}

MISLEADING_TERMS: tuple[str, ...] = (
    "guaranteed",
    "100% proven",
    "never fails",
    "secret cure",
    "doctors hate",
)


@register_check(CheckName.PLATFORM_POLICY)
def check_platform_policy(ctx: CheckContext) -> TestCheck:
    text = ctx.content_text()
    reasons: list[str] = []
    verdict = Verdict.PASS

    for category, terms in CATEGORY_TERMS.items():
        found = find_terms(text, terms)
        if not found:
            continue
        severity = CATEGORY_SEVERITY.get(category, Verdict.WARN)
        reasons.append(f"{category} policy signals: {', '.join(found)}")
        verdict = worst_verdict([verdict, severity])

    if ctx.channel is not None and ctx.channel.banned_topics:
        banned = find_terms(text, ctx.channel.banned_topics)
        if banned:
            reasons.append(f"Channel banned topics present: {', '.join(banned)}")
            verdict = Verdict.FAIL

    blocked = find_terms(text, ctx.settings.extra_blocked_words)
    if blocked:
        reasons.append(f"Blocklisted terms present: {', '.join(blocked)}")
        verdict = Verdict.FAIL

    misleading = find_terms(text, MISLEADING_TERMS)
    if misleading:
        reasons.append(f"Misleading-claim phrasing: {', '.join(misleading)}")
        verdict = worst_verdict([verdict, Verdict.WARN])

    if not reasons:
        reasons.append("No platform-policy, blocklist or misleading-claim signals found")
    return TestCheck(
        name=CheckName.PLATFORM_POLICY,
        verdict=verdict,
        reasons=reasons,
        timestamps=[ctx.now],
    )
