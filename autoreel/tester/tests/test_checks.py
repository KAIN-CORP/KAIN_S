"""Unit tests for each pluggable check."""

from __future__ import annotations

from uuid import uuid4

from app.checks.ai_disclosure import check_ai_disclosure
from app.checks.copyright import check_copyright
from app.checks.factual import check_factual
from app.checks.legal_defamation import check_legal_defamation
from app.checks.metadata import check_metadata
from app.checks.originality import check_originality
from app.checks.platform_policy import check_platform_policy
from app.checks.technical import check_technical
from app.config import TesterSettings as Settings
from app.registry import registered_checks
from shared.db.models import BriefRecord, Channel
from shared.schemas import CheckName, Verdict
from tests.helpers import (
    SAMPLE_NARRATION,
    make_brief,
    make_context,
    make_manifest,
    make_script,
    seed_job,
    seed_video,
)


def test_registry_has_all_eight_checks() -> None:
    import app.checks  # noqa: F401  (registers the modules)

    assert set(registered_checks()) == set(CheckName)
    assert len(registered_checks()) == 8


def test_every_check_returns_aware_timestamps(storage, db) -> None:
    import app.checks  # noqa: F401

    ctx = make_context(storage=storage, db=db)
    for name, check in registered_checks().items():
        result = check(ctx)
        assert result.name is name
        assert result.timestamps
        assert all(ts.tzinfo is not None for ts in result.timestamps)


def test_technical_fails_without_video(storage, db) -> None:
    ctx = make_context(storage=storage, db=db, video=False)
    result = check_technical(ctx)
    assert result.verdict is Verdict.FAIL
    assert any("Video file is missing" in reason for reason in result.reasons)


def test_technical_passes_with_placeholder_media(storage, db) -> None:
    ctx = make_context(storage=storage, db=db)
    result = check_technical(ctx)
    assert result.verdict is Verdict.PASS


def test_factual_warns_on_unsupported_fact(storage, db, channel: Channel) -> None:
    brief = make_brief(channel.id)
    script = make_script(facts_used=["Aliens built the lighthouse in 1792."])
    ctx = make_context(storage=storage, db=db, brief=brief, script=script)
    result = check_factual(ctx)
    assert result.verdict is Verdict.WARN
    assert any("not supported by the brief" in reason for reason in result.reasons)


def test_factual_llm_mock_fallback(storage, db, channel: Channel) -> None:
    from shared.providers.mock import MockLLM

    brief = make_brief(channel.id)
    ctx = make_context(storage=storage, db=db, brief=brief, llm=MockLLM())
    result = check_factual(ctx)
    assert result.verdict is Verdict.PASS
    assert any("no parsable verdict" in reason for reason in result.reasons)


def test_copyright_missing_license_warns(storage, db) -> None:
    script = make_script(assets=[{"name": "clip.mp4"}])
    ctx = make_context(storage=storage, db=db, script=script)
    result = check_copyright(ctx)
    assert result.verdict is Verdict.WARN
    assert any("no license" in reason for reason in result.reasons)


def test_copyright_unlicensed_asset_fails(storage, db) -> None:
    script = make_script(assets=[{"name": "clip.mp4", "license": "all rights reserved"}])
    ctx = make_context(storage=storage, db=db, script=script)
    assert check_copyright(ctx).verdict is Verdict.FAIL


def test_copyright_excessive_quotation_fails(storage, db) -> None:
    quote = "q" * 200
    script = make_script(narration=f'"{quote}"', quotes=[quote])
    ctx = make_context(storage=storage, db=db, script=script)
    assert check_copyright(ctx).verdict is Verdict.FAIL


def test_legal_defamation_allegation_without_source_fails(storage, db) -> None:
    script = make_script(
        narration="John Smith murdered his business partner.", sources=[]
    )
    ctx = make_context(storage=storage, db=db, script=script)
    result = check_legal_defamation(ctx)
    assert result.verdict is Verdict.FAIL
    assert any("named person" in reason for reason in result.reasons)


def test_legal_defamation_minor_terms_warn(storage, db) -> None:
    script = make_script(narration="The child walked along the pier.")
    ctx = make_context(storage=storage, db=db, script=script)
    result = check_legal_defamation(ctx)
    assert result.verdict is Verdict.WARN
    assert any("minors" in reason for reason in result.reasons)


def test_platform_policy_extra_blocklist_fails(storage, db) -> None:
    settings = Settings(extra_blocked_words=("forbidden",))
    script = make_script(narration="This is forbidden knowledge.")
    ctx = make_context(storage=storage, db=db, settings=settings, script=script)
    result = check_platform_policy(ctx)
    assert result.verdict is Verdict.FAIL
    assert any("Blocklisted" in reason for reason in result.reasons)


def test_platform_policy_channel_banned_topic_fails(storage, db, channel: Channel) -> None:
    channel.banned_topics = ["lighthouse"]
    db.commit()
    ctx = make_context(storage=storage, db=db, channel=channel)
    assert check_platform_policy(ctx).verdict is Verdict.FAIL


def test_ai_disclosure_missing_fails(storage, db, channel: Channel) -> None:
    job_id = uuid4()
    manifest = make_manifest(channel.id, job_id, ai_disclosure=False)
    ctx = make_context(storage=storage, db=db, manifest=manifest, job_id=job_id)
    result = check_ai_disclosure(ctx)
    assert result.verdict is Verdict.FAIL
    assert any("ai_disclosure" in reason for reason in result.reasons)


def test_metadata_clickbait_mismatch_warns(storage, db) -> None:
    job_id = uuid4()
    manifest = make_manifest(
        uuid4(), job_id, title="Shocking Secrets About Quantum Computers"
    )
    ctx = make_context(storage=storage, db=db, manifest=manifest, job_id=job_id)
    result = check_metadata(ctx)
    assert result.verdict is Verdict.WARN
    assert any("Clickbait" in reason for reason in result.reasons)


def test_metadata_hashtag_limit_warns(storage, db) -> None:
    job_id = uuid4()
    manifest = make_manifest(
        uuid4(), job_id, hashtags=[f"#tag{index}" for index in range(20)]
    )
    ctx = make_context(storage=storage, db=db, manifest=manifest, job_id=job_id)
    result = check_metadata(ctx)
    assert result.verdict is Verdict.WARN
    assert any("hashtags exceed" in reason for reason in result.reasons)


def test_originality_near_duplicate_fails(storage, db, channel: Channel) -> None:
    prior_job = seed_job(db, channel)
    seed_video(db, prior_job, channel, script={"narration": SAMPLE_NARRATION})
    job = seed_job(db, channel)
    ctx = make_context(storage=storage, db=db, channel=channel, job=job)
    result = check_originality(ctx)
    assert result.verdict is Verdict.FAIL
    assert any("Near-duplicate" in reason for reason in result.reasons)


def test_originality_topic_repeat_warns(storage, db, channel: Channel) -> None:
    db.add(
        BriefRecord(channel_id=channel.id, payload={"topic": "The lighthouse tides"})
    )
    db.commit()
    brief = make_brief(channel.id, topic="The lighthouse tides")
    ctx = make_context(storage=storage, db=db, channel=channel, brief=brief)
    result = check_originality(ctx)
    assert result.verdict is Verdict.WARN
    assert any("Topic repeats" in reason for reason in result.reasons)
