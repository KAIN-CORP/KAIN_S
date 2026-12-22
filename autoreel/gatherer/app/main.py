"""AutoReel Gatherer API entrypoint."""

from __future__ import annotations

from app.routers import ideas, research
from shared.runtime import create_service_app

app = create_service_app(
    "gatherer",
    "Research agent: collects sources, scores, dedupes, verifies and writes creation briefs.",
)
app.include_router(research.router)
app.include_router(ideas.router)
