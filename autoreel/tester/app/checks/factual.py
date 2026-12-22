"""Factual grounding check.

Compares the script's ``facts_used`` with the brief's ``key_facts``, flags
classic unsupported-claim phrasing, and optionally asks an independent LLM for
a second opinion. The LLM is optional: without one (or when it returns
unparseable output) the deterministic heuristics decide.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

from app.context import CheckContext
from app.registry import register_check
from app.text import overlap_ratio
from shared.schemas import CheckName, ClaimConfidence, TestCheck, Verdict

logger = logging.getLogger(__name__)

#: Claims that sound sourced but usually are not.
UNSOURCED_PATTERNS: tuple[str, ...] = (
    r"\bstudies (?:show|prove)\b",
    r"\bscientists (?:say|agree)\b",
    r"\bexperts (?:say|agree)\b",
    r"\bdoctors (?:say|recommend)\b",
    r"\bresearch (?:shows|proves)\b",
    r"\beveryone knows\b",
    r"\bthey say\b",
    r"\bit is (?:known|proven) that\b",
    r"\b100% (?:true|proven|effective)\b",
    r"\bno one (?:talks about|knows)\b",
)

#: Minimum token overlap for a used fact to count as supported by a brief claim.
SUPPORT_THRESHOLD = 0.45

LLM_SYSTEM = (
    "You are a factual reviewer. Compare the narration with the brief's key "
    "facts. Reply with exactly one line 'VERDICT: pass|warn|fail' followed by "
    "short reasons. Never invent sources."
)


def _facts_used(script: dict[str, Any]) -> list[str]:
    raw = script.get("facts_used") or []
    facts: list[str] = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str) and item.strip():
                facts.append(item.strip())
            elif isinstance(item, dict):
                claim = item.get("claim") or item.get("text")
                if isinstance(claim, str) and claim.strip():
                    facts.append(claim.strip())
    return facts


def _brief_claims(ctx: CheckContext) -> list[tuple[str, ClaimConfidence]]:
    if ctx.brief is None:
        return []
    return [(fact.claim, fact.confidence) for fact in ctx.brief.key_facts]


def _llm_factual_review(ctx: CheckContext, narration: str) -> tuple[Verdict | None, list[str]]:
    """Optional LLM review. Returns (verdict, reasons); never raises."""
    if ctx.llm is None or not narration.strip():
        return None, []
    claims = "; ".join(claim for claim, _ in _brief_claims(ctx)) or "(no brief facts)"
    prompt = (
        f"Brief key facts: {claims}\n\n"
        f"Narration:\n{narration[:6000]}\n\n"
        "Are any claims in the narration unsupported or contradicted by the key facts?"
    )
    try:
        result = asyncio.run(
            ctx.llm.generate(prompt, system=LLM_SYSTEM, max_tokens=250, temperature=0.0)
        )
    except Exception as exc:  # provider failure must not fail the check
        logger.warning("llm_factual_review_failed", extra={"job_id": str(ctx.job_id), "error": str(exc)})
        return None, [f"LLM factual review unavailable ({type(exc).__name__}); heuristic result used"]
    match = re.search(r"VERDICT:\s*(pass|warn|fail)", result.text, re.IGNORECASE)
    if not match:
        # Mock providers and chatty models return prose; ignore it.
        return None, ["LLM factual review returned no parsable verdict; heuristic result used"]
    verdict = Verdict(match.group(1).lower())
    summary = " ".join(result.text.strip().split())
    if verdict is Verdict.PASS:
        return Verdict.PASS, [f"LLM factual review: {summary[:300]}"]
    return verdict, [f"LLM factual review: {summary[:300]}"]


@register_check(CheckName.FACTUAL)
def check_factual(ctx: CheckContext) -> TestCheck:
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

    narration = ctx.narration()
    facts = _facts_used(ctx.script)
    claims = _brief_claims(ctx)

    if ctx.brief is None:
        warn("Brief not available; facts_used could not be verified against key_facts")
    elif facts:
        unsupported: list[str] = []
        for fact in facts:
            scored = [(overlap_ratio(fact, claim), claim, confidence) for claim, confidence in claims]
            best_score, best_claim, confidence = max(scored, default=(0.0, "", ClaimConfidence.UNCONFIRMED))
            if best_score < SUPPORT_THRESHOLD:
                unsupported.append(fact)
            elif confidence is ClaimConfidence.UNCONFIRMED:
                warn(f"Uses an unconfirmed brief fact: {best_claim[:120]}")
        if unsupported:
            for fact in unsupported:
                warn(f"Fact not supported by the brief: {fact[:140]}")
            if len(unsupported) >= 2 and len(unsupported) / len(facts) > 0.5:
                fail(
                    f"{len(unsupported)} of {len(facts)} used facts are unsupported by the brief"
                )
    elif narration:
        reasons.append("Script declares no facts_used; only narration heuristics applied")

    for pattern in UNSOURCED_PATTERNS:
        match = re.search(pattern, narration, re.IGNORECASE)
        if match:
            warn(f"Unsourced-claim phrasing: '{match.group(0)}'")

    has_sources = bool(ctx.sources())
    if verdict is not Verdict.PASS and not has_sources:
        reasons.append("No source URLs provided in script.json or the brief")

    llm_verdict, llm_reasons = _llm_factual_review(ctx, narration)
    reasons.extend(llm_reasons)
    if llm_verdict is Verdict.FAIL:
        fail("Independent LLM review flagged the factual claims")
    elif llm_verdict is Verdict.WARN:
        warn("Independent LLM review has factual concerns")

    if not reasons:
        reasons.append("Used facts match the brief and no unsupported-claim phrasing found")
    return TestCheck(
        name=CheckName.FACTUAL, verdict=verdict, reasons=reasons, timestamps=[ctx.now]
    )
