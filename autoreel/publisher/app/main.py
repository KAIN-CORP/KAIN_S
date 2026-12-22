"""AutoReel Publisher API entrypoint."""

from __future__ import annotations

from shared.runtime import create_service_app

from app.api import router

app = create_service_app(
    "publisher",
    "Browser publisher: posts approved AutoReel videos to YouTube and Instagram "
    "through persistent Playwright profiles, with a vision loop and safety rails.",
)
app.include_router(router)
