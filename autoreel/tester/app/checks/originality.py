"""Originality check.

Jaccard similarity of the script against the channel's recent ``Video.script``
rows and against the channel's recent brief topics.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from app.context import CheckContext
from app.registry import register_check
from app.text import jaccard, word_count
from shared.db.models import BriefRecord, Video
from shared.schemas import CheckName, TestCheck, Verdict


def _script_text(script: dict[str, Any]) -> str:
    parts: list[str] = []
    for key in ("narration", "script", "text", "title", "summary"):
        value = script.get(key)
        if isinstance(value, str) and value.strip():
            parts.append(value)
    return "\n".join(parts)


@register_check(CheckName.ORIGINALITY)
def check_originality(ctx: CheckContext) -> TestCheck:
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

    text = ctx.narration() or ctx.manifest.description or ctx.manifest.title
    if word_count(text) < 20:
        warn("Too little script text to judge originality reliably")

    if ctx.db is None:
        warn("No database session; recent-video comparison skipped")
    else:
        stmt = (
            select(Video)
            .where(
                Video.channel_id == ctx.manifest.channel_id,
                Video.job_id != ctx.job_id,
            )
            .order_by(Video.created_at.desc())
            .limit(ctx.settings.originality_recent_videos)
        )
        videos = list(ctx.db.scalars(stmt))
        best_similarity = 0.0
        best_video_id = None
        for video in videos:
            other = _script_text(video.script or {})
            if word_count(other) < 20:
                continue
            similarity = jaccard(text, other)
            if similarity > best_similarity:
                best_similarity = similarity
                best_video_id = video.id
        if best_similarity >= ctx.settings.originality_fail_threshold:
            fail(
                f"Near-duplicate of a recent video ({best_similarity:.0%} similarity, "
                f"video {best_video_id})"
            )
        elif best_similarity >= ctx.settings.originality_warn_threshold:
            warn(
                f"High similarity to a recent video ({best_similarity:.0%}, "
                f"video {best_video_id})"
            )
        else:
            reasons.append(
                f"Low similarity ({best_similarity:.0%}) across {len(videos)} recent video(s)"
            )

        topic = ctx.brief.topic if ctx.brief is not None else ctx.manifest.title
        brief_id = ctx.brief.brief_id if ctx.brief is not None else None
        topic_stmt = (
            select(BriefRecord)
            .where(BriefRecord.channel_id == ctx.manifest.channel_id)
            .order_by(BriefRecord.created_at.desc())
            .limit(10)
        )
        if ctx.job is not None and ctx.job.brief_id is not None:
            topic_stmt = topic_stmt.where(BriefRecord.id != ctx.job.brief_id)
        for record in ctx.db.scalars(topic_stmt):
            payload = record.payload if isinstance(record.payload, dict) else {}
            other_topic = payload.get("topic")
            if not isinstance(other_topic, str):
                continue
            if brief_id is not None and payload.get("brief_id") == str(brief_id):
                continue
            if jaccard(topic, other_topic) >= ctx.settings.topic_similarity_warn:
                warn(f"Topic repeats a recent brief: {other_topic[:100]}")
                break

    if not reasons:
        reasons.append("No near-duplicates found among recent channel content")
    return TestCheck(
        name=CheckName.ORIGINALITY, verdict=verdict, reasons=reasons, timestamps=[ctx.now]
    )
