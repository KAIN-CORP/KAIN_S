"""Live-mode guard: real posting is opt-in."""

from __future__ import annotations

from fastapi.testclient import TestClient
from shared.db.models import Job
from shared.storage import LocalStorage

from app import api as api_module
from app import tasks as tasks_module
from tests.conftest import make_runtime, write_ready_manifest, youtube_driver


def test_api_forces_dry_run_when_live_mode_off(
    client: TestClient,
    app,
    storage: LocalStorage,
    job: Job,
    publisher_settings,
) -> None:
    app.dependency_overrides[api_module.get_runtime] = lambda: make_runtime(
        youtube_driver()
    )
    app.dependency_overrides[api_module.get_config] = lambda: publisher_settings
    write_ready_manifest(storage, job)

    # The caller did not ask for a dry run, but live mode is off.
    response = client.post(f"/api/v1/publish/{job.id}?sync=true")

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "dry_run"


def test_tick_skips_when_live_mode_off(monkeypatch, publisher_settings) -> None:
    assert publisher_settings.live_mode is False
    monkeypatch.setattr(
        tasks_module, "get_publisher_settings", lambda: publisher_settings
    )
    result = tasks_module.publish_tick()
    assert result == {"dispatched": [], "skipped": "live_mode_disabled"}
