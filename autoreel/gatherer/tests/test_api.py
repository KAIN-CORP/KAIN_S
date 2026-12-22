"""API surface: health, sync research run, ideas and briefs."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from shared.db.models import BriefRecord, BriefStatus, Idea, IdeaStatus
from shared.schemas import Brief, ClaimConfidence, KeyFact

from app.sources.base import RawItem
from app.sources.mock import MockSource


def test_healthz(client) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "gatherer"}


def test_unknown_channel_returns_404(client) -> None:
    response = client.post("/api/v1/research/run?sync=true", json={"channel_id": str(uuid4())})
    assert response.status_code == 404


def test_sync_run_then_list_and_fetch(client, db, channel, storage, now, monkeypatch) -> None:
    import app.research as research_module

    items = [
        RawItem(
            title="Drought evidence at Roanoke colony site",
            url="https://news.example.com/a",
            source="mock",
            summary="Layers in the sediment.",
            published_at=now - timedelta(hours=1),
            engagement=500,
            query="mysteries",
        ),
        RawItem(
            title="Drought evidence found in Roanoke colony records",
            url="https://history.example.org/b",
            source="mock",
            summary="Letters mention dry years.",
            published_at=now - timedelta(hours=3),
            engagement=200,
            query="mysteries",
        ),
    ]
    monkeypatch.setattr(
        research_module, "build_default_sources", lambda *args, **kwargs: [MockSource(items)]
    )
    monkeypatch.setattr(research_module, "build_storage", lambda settings: storage)

    response = client.post(
        "/api/v1/research/run?sync=true", json={"channel_id": str(channel.id)}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "briefed"
    assert body["brief_id"] and body["idea_id"] and body["job_id"]

    ideas = client.get(f"/api/v1/ideas?channel_id={channel.id}")
    assert ideas.status_code == 200
    assert len(ideas.json()) == 1
    assert ideas.json()[0]["id"] == body["idea_id"]

    brief = client.get(f"/api/v1/research/briefs/{body['brief_id']}")
    assert brief.status_code == 200
    payload = brief.json()
    assert payload["status"] == "ready"
    assert payload["payload"]["brief_id"] == body["brief_id"]
    assert payload["payload"]["channel_id"] == str(channel.id)


def test_list_ideas_filters(client, db, channel) -> None:
    db.add(Idea(channel_id=channel.id, topic="One", score=10, status=IdeaStatus.NEW))
    db.add(Idea(channel_id=channel.id, topic="Two", score=20, status=IdeaStatus.ACCEPTED))
    db.commit()

    all_ideas = client.get("/api/v1/ideas").json()
    assert len(all_ideas) == 2
    accepted = client.get("/api/v1/ideas?status=accepted").json()
    assert [idea["topic"] for idea in accepted] == ["Two"]


def test_get_brief_and_404(client, db, channel) -> None:
    brief = Brief(
        brief_id=uuid4(),
        channel_id=channel.id,
        format="short",
        topic="API brief",
        angle="An angle",
        hook="A hook",
        key_facts=[
            KeyFact(
                claim="A confirmed claim",
                sources=["https://a.example.com/x", "https://b.example.com/y"],
                confidence=ClaimConfidence.CONFIRMED,
            )
        ],
        tone="calm",
        target_length=45,
        trend_score=55,
        deadline=datetime(2026, 6, 2, tzinfo=timezone.utc),
    )
    db.add(
        BriefRecord(
            id=brief.brief_id,
            channel_id=channel.id,
            payload=brief.model_dump(mode="json"),
            status=BriefStatus.READY,
        )
    )
    db.commit()

    response = client.get(f"/api/v1/research/briefs/{brief.brief_id}")
    assert response.status_code == 200
    assert response.json()["payload"]["topic"] == "API brief"

    missing = client.get(f"/api/v1/research/briefs/{uuid4()}")
    assert missing.status_code == 404
