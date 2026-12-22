"""Copyright check.

Reads the asset license ledger from ``script.json`` and flags missing or
explicitly unlicensed assets, then applies an excessive-quotation heuristic.
"""

from __future__ import annotations

from typing import Any

from app.context import CheckContext
from app.registry import register_check
from app.text import quoted_spans
from shared.schemas import CheckName, TestCheck, Verdict

LICENSE_KEYS = ("license", "licence", "rights")

#: License values that mean "we do not actually have a license".
BAD_LICENSES = frozenset(
    {"unknown", "unlicensed", "none", "n/a", "all rights reserved", "copyrighted", "proprietary"}
)


def _assets(script: dict[str, Any]) -> list[dict[str, Any]]:
    raw = script.get("assets") or []
    assets: list[dict[str, Any]] = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                assets.append(item)
            elif isinstance(item, str):
                assets.append({"name": item})
    return assets


@register_check(CheckName.COPYRIGHT)
def check_copyright(ctx: CheckContext) -> TestCheck:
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

    assets = _assets(ctx.script)
    if not assets:
        warn("No asset license ledger in script.json")
    for asset in assets:
        name = asset.get("name") or asset.get("path") or asset.get("file") or "asset"
        license_value = next(
            (str(asset[key]).strip() for key in LICENSE_KEYS if asset.get(key)), None
        )
        if not license_value:
            warn(f"Asset '{name}' has no license recorded")
            continue
        if license_value.lower() in BAD_LICENSES:
            fail(f"Asset '{name}' is not licensed for reuse ({license_value})")

    narration = ctx.narration()
    raw_quotes = ctx.script.get("quotes")
    quotes: list[str] = []
    if isinstance(raw_quotes, list):
        quotes = [str(quote) for quote in raw_quotes if quote]
    quotes.extend(quoted_spans(narration))

    if quotes:
        quoted_chars = sum(len(quote) for quote in quotes)
        total_chars = max(len(narration), quoted_chars, 1)
        ratio = quoted_chars / total_chars
        longest = max(len(quote) for quote in quotes)
        if ratio > ctx.settings.quote_fail_ratio:
            fail(f"Excessive quotation: {ratio:.0%} of the script is quoted material")
        elif ratio > ctx.settings.quote_warn_ratio:
            warn(f"Heavy quotation: {ratio:.0%} of the script is quoted material")
        if longest > ctx.settings.quote_warn_length:
            warn(f"A single quotation is {longest} characters long")

    if not reasons:
        reasons.append("Asset licenses recorded and no excessive quotation detected")
    return TestCheck(
        name=CheckName.COPYRIGHT, verdict=verdict, reasons=reasons, timestamps=[ctx.now]
    )
