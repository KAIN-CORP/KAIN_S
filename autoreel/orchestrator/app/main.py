"""AutoReel Orchestrator API entrypoint."""

from __future__ import annotations

import logging
import time
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.routers import (
    accounts,
    alerts,
    auth,
    budgets,
    channels,
    costs,
    health,
    ideas,
    instructions,
    jobs,
    library,
    logs,
    providers,
    secrets,
    settings as settings_router,
)
from shared.config import get_settings
from shared.logging import configure_logging

settings = get_settings()
configure_logging("orchestrator", settings.log_level)
logger = logging.getLogger("orchestrator")

app = FastAPI(
    title="AutoReel Orchestrator",
    version="0.1.0",
    description=(
        "Coordinates the AutoReel agent pipeline. Owns authentication, the job "
        "state machine and the audit trail."
    ),
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    """Attach a request id and emit one structured log line per request."""
    request_id = request.headers.get("x-request-id") or str(uuid4())
    started = time.perf_counter()
    response = await call_next(request)
    duration_ms = round((time.perf_counter() - started) * 1000, 2)
    response.headers["X-Request-ID"] = request_id
    logger.info(
        "http_request",
        extra={
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "status_code": response.status_code,
            "duration_ms": duration_ms,
        },
    )
    return response


app.include_router(health.router)
app.include_router(auth.router)
app.include_router(jobs.router)
app.include_router(secrets.router)
app.include_router(providers.router)
app.include_router(costs.router)
app.include_router(settings_router.router)
app.include_router(budgets.router)
app.include_router(alerts.router)
app.include_router(channels.router)
app.include_router(library.router)
app.include_router(logs.router)
app.include_router(accounts.router)
app.include_router(ideas.router)
app.include_router(instructions.router)
