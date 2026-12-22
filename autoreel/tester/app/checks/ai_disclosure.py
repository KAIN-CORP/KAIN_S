"""AI disclosure check.

AutoReel output is synthetic by definition, so ``manifest.ai_disclosure`` must
be true unless the script explicitly says the content is not synthetic. The
platform's altered/synthetic flag is what keeps realistic AI people, voices and
events compliant.
"""

from __future__ import annotations

from typing import Any

from app.context import CheckContext
from app.registry import register_check
from shared.schemas import CheckName, TestCheck, Verdict


def _generated_assets(script: dict[str, Any]) -> list[str]:
    names: list[str] = []
    assets = script.get("assets")
    if not isinstance(assets, list):
        return names
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        license_value = str(asset.get("license") or "").lower()
        if license_value.startswith("generated") or license_value.startswith("synthetic"):
            names.append(str(asset.get("name") or "asset"))
    return names


@register_check(CheckName.AI_DISCLOSURE)
def check_ai_disclosure(ctx: CheckContext) -> TestCheck:
    script = ctx.script
    generated = _generated_assets(script)
    cloned_voice = bool(script.get("voice_clone") or script.get("cloned_voice"))
    synthetic_marker = script.get("synthetic")

    # Absent an explicit marker, assume synthetic: this pipeline generates media.
    synthetic = True if synthetic_marker is None else bool(synthetic_marker)
    synthetic = synthetic or bool(generated) or cloned_voice

    if synthetic and not ctx.manifest.ai_disclosure:
        reasons = [
            "Synthetic content requires ai_disclosure=true on the manifest"
        ]
        if generated:
            reasons.append(f"Generated assets: {', '.join(generated)}")
        if cloned_voice:
            reasons.append("Cloned/synthetic voice detected")
        return TestCheck(
            name=CheckName.AI_DISCLOSURE,
            verdict=Verdict.FAIL,
            reasons=reasons,
            timestamps=[ctx.now],
        )

    if ctx.manifest.ai_disclosure:
        reason = "ai_disclosure is set; synthetic content is labelled for the platform"
    else:
        reason = "No synthetic content detected; no disclosure required"
    return TestCheck(
        name=CheckName.AI_DISCLOSURE,
        verdict=Verdict.PASS,
        reasons=[reason],
        timestamps=[ctx.now],
    )
