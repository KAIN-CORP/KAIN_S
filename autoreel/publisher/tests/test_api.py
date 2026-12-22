"""Publisher API: health, sync dry run, queued run, logs and error mapping."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from shared.db.models import Job, PublishLog, PublishStatus
from shared.schemas.common import ManifestStatus, Platform
from shared.storage import LocalStorage

from app import api as api_module
from tests.conftest import (
    RecordingAlerter,
    ScriptedVision,
    make_runtime,
    write_ready_manifest,
    youtube_driver,
)


def test_healthz(client: TestClient) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "publisher"}


def test_publish_sync_dry_run(
    client: TestClient, app, storage: LocalStorage, job: Job
) -> None:
    app.dependency_overrides[api_module.get_runtime] = lambda: make_runtime(
        youtube_driver(), vision=ScriptedVision([]), alerter=RecordingAlerter()
    )
    write_ready_manifest(storage, job)

    response = client.post(f"/api/v1/publish/{job.id}?dry_run=true&sync=true")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "dry_run"
    assert body["job_id"] == str(job.id)
    assert "publish:skipped(dry_run)" in body["steps"]
    assert body["screenshots"]


def test_publish_unknown_job(client: TestClient) -> None:
    response = client.post(f"/api/v1/publish/{uuid4()}?sync=true")
    assert response.status_code == 404


def test_publish_missing_manifest(
    client: TestClient, app, job: Job
) -> None:
    app.dependency_overrides[api_module.get_runtime] = lambda: make_runtime(
        youtube_driver()
    )
    response = client.post(f"/api/v1/publish/{job.id}?sync=true")
    assert response.status_code == 404


def test_publish_manifest_not_approved(
    client: TestClient, app, storage: LocalStorage, job: Job
) -> None:
    app.dependency_overrides[api_module.get_runtime] = lambda: make_runtime(
        youtube_driver()
    )
    write_ready_manifest(storage, job, status=ManifestStatus.DRAFT)

    response = client.post(f"/api/v1/publish/{job.id}?sync=true&dry_run=true")

    assert response.status_code == 409
    assert "approved" in response.json()["detail"]


def test_publish_queues_when_not_sync(
    client: TestClient, app, job: Job, monkeypatch
) -> None:
    calls: list[tuple] = []

    def fake_delay(*args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(id="task-123")

    monkeypatch.setattr(api_module.publish_job_task, "delay", fake_delay)

    response = client.post(f"/api/v1/publish/{job.id}?dry_run=true")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "queued"
    assert body["task_id"] == "task-123"
    assert calls == [((str(job.id),), {"dry_run": True})]


def test_list_logs(client: TestClient, db: Session, job: Job) -> None:
    db.add(
        PublishLog(
            job_id=job.id,
            platform=Platform.YOUTUBE,
            status=PublishStatus.PUBLISHED,
            url="https://youtube.com/watch?v=1",
            screenshots=["screens/1.png"],
            published_at=datetime.now(timezone.utc),
        )
    )
    db.commit()

    response = client.get(f"/api/v1/publish/logs?job_id={job.id}")

    assert response.status_code == 200
    entries = response.json()
    assert len(entries) == 1
    assert entries[0]["job_id"] == str(job.id)
    assert entries[0]["status"] == "published"
    assert entries[0]["url"] == "https://youtube.com/watch?v=1"
    # Never exposes profile or credential data.
    assert "profile_ref" not in entries[0]
    assert "cookies" not in entries[0]
