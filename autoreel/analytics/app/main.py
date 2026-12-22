"""AutoReel Analytics API entrypoint."""

from __future__ import annotations

from app.routers import analytics
from shared.runtime import create_service_app

app = create_service_app(
    "analytics",
    description=(
        "Collects published-video performance at the 1h/24h/7d windows, ranks "
        "what works per channel and produces weekly reports for the learning loop."
    ),
)

app.include_router(analytics.router)
