"""Creator API entrypoint (FastAPI + Celery worker in ``app.worker``)."""

from __future__ import annotations

from shared.runtime import create_service_app

from app.routers import videos

app = create_service_app(
    "creator",
    "Video production agent: validated brief -> script, voice, visuals, "
    "captions, assembly, metadata and the ready_test handoff.",
)
app.include_router(videos.router)
