"""Read-only library and global audit log endpoints."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from shared.db.models import Channel, Job, Video, VideoStatus
from shared.schemas.common import VideoFormat


def _job_and_video(db: Session, channel: Channel) -> tuple[Job, Video]:
    job = Job(channel_id=channel.id, status="CREATED", idempotency_key="library-job")
    db.add(job)
    db.commit()
    db.refresh(job)
    video = Video(
        job_id=job.id,
        channel_id=channel.id,
        format=VideoFormat.SHORT,
        file_url="file:///handoff/ready_test/demo/video.mp4",
        thumbnail_url="file:///handoff/ready_test/demo/thumbnail.jpg",
        script={"scenes": []},
        metadata_={"title": "Demo"},
        ai_disclosure=True,
        status=VideoStatus.CREATED,
    )
    db.add(video)
    db.commit()
    db.refresh(video)
    return job, video


def test_library_lists_and_filters(
    client: TestClient, owner_headers: dict[str, str], channel: Channel, db: Session
) -> None:
    job, video = _job_and_video(db, channel)

    listed = client.get("/api/v1/library", headers=owner_headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert listed.json()[0]["id"] == str(video.id)

    by_channel = client.get(
        f"/api/v1/library?channel_id={channel.id}", headers=owner_headers
    )
    assert len(by_channel.json()) == 1

    by_other_job = client.get(
        "/api/v1/library?job_id=00000000-0000-0000-0000-000000000000",
        headers=owner_headers,
    )
    assert by_other_job.json() == []

    assert client.get("/api/v1/library").status_code == 401


def test_audit_log_lists_and_filters(
    client: TestClient, owner_headers: dict[str, str], channel: Channel
) -> None:
    job = client.post(
        "/api/v1/jobs",
        headers=owner_headers,
        json={"channel_id": str(channel.id), "idempotency_key": "logs-job"},
    ).json()
    client.post(
        f"/api/v1/jobs/{job['id']}/transition",
        headers=owner_headers,
        json={"target": "BRIEFED"},
    )

    all_logs = client.get("/api/v1/logs", headers=owner_headers)
    assert all_logs.status_code == 200
    assert len(all_logs.json()) == 2

    transitions = client.get("/api/v1/logs?action=job.transition", headers=owner_headers)
    assert len(transitions.json()) == 1
    assert transitions.json()[0]["entity_id"] == job["id"]

    by_entity = client.get(f"/api/v1/logs?entity_type=job&entity_id={job['id']}", headers=owner_headers)
    assert len(by_entity.json()) == 2

    assert client.get("/api/v1/logs").status_code == 401
