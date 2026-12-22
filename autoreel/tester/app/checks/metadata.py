"""Metadata check.

Title/description/hashtag limits, clickbait-vs-content mismatch, blocklisted
words and consistency between the manifest and the script.
"""

from __future__ import annotations

from app.context import CheckContext
from app.registry import register_check
from app.text import find_terms, normalize, tokens
from shared.schemas import CheckName, TestCheck, Verdict

CLICKBAIT_PHRASES: tuple[str, ...] = (
    "you won't believe",
    "shocking",
    "gone wrong",
    "exposed",
    "insane",
    "nobody expected",
    "must see",
)

#: Minimum share of title keywords that must appear in the script/description.
TITLE_COVERAGE_MIN = 0.34


@register_check(CheckName.METADATA)
def check_metadata(ctx: CheckContext) -> TestCheck:
    manifest = ctx.manifest
    reasons: list[str] = []
    verdict = Verdict.PASS

    def warn(reason: str) -> None:
        nonlocal verdict
        reasons.append(reason)
        if verdict is Verdict.PASS:
            verdict = Verdict.WARN

    title = manifest.title.strip()
    if len(title) > ctx.settings.title_warn_length:
        warn(f"Title is {len(title)} characters; it may be truncated in feeds")
    if len(title) < 10:
        warn("Title is very short")
    letters = [char for char in title if char.isalpha()]
    if letters and sum(char.isupper() for char in letters) / len(letters) > 0.6:
        warn("Title is mostly uppercase")

    lowered_title = title.lower()
    for phrase in CLICKBAIT_PHRASES:
        if phrase in lowered_title:
            warn(f"Clickbait phrasing in title: '{phrase}'")

    if not manifest.description.strip():
        warn("Description is empty")
    elif len(manifest.description.strip()) < 20:
        warn("Description is very short")

    hashtags = [tag.strip() for tag in manifest.hashtags]
    if len(hashtags) > ctx.settings.max_hashtags:
        warn(
            f"{len(hashtags)} hashtags exceed the platform limit "
            f"({ctx.settings.max_hashtags}); they may all be ignored"
        )
    if len({tag.lower() for tag in hashtags}) != len(hashtags):
        warn("Duplicate hashtags")
    for tag in hashtags:
        if " " in tag:
            warn(f"Hashtag contains a space: '{tag}'")

    metadata_text = " ".join([title, manifest.description, *hashtags])
    blocked = find_terms(metadata_text, ctx.settings.extra_blocked_words)
    if blocked:
        warn(f"Blocklisted words in metadata: {', '.join(blocked)}")

    title_tokens = tokens(title)
    body = f"{ctx.narration()}\n{manifest.description}"
    if title_tokens:
        coverage = len(title_tokens & tokens(body)) / len(title_tokens)
        if coverage < TITLE_COVERAGE_MIN:
            warn(
                f"Title promises topics barely present in the content "
                f"(keyword coverage {coverage:.0%})"
            )

    script_title = ctx.script.get("title")
    if isinstance(script_title, str) and script_title.strip():
        if normalize(script_title) != normalize(title):
            warn("Manifest title differs from the script title")

    if not reasons:
        reasons.append("Metadata lengths, hashtags and title/content match look good")
    return TestCheck(
        name=CheckName.METADATA, verdict=verdict, reasons=reasons, timestamps=[ctx.now]
    )
