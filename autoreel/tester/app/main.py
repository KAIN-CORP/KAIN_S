"""AutoReel Tester API entrypoint."""

from __future__ import annotations

import logging
import time
from uuid import uuid4

from fastapi import Request

from app.routers import review, tests
from shared.runtime import create_service_app

logger = logging.getLogger("tester")

app = create_service_app(
    "tester",
    "Independent QA and compliance gate: technical, factual, copyright, "
    "legal, platform-policy, AI-disclosure, metadata and originality checks.",
)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    """Attach a request id and emit one structured JSON log line per request."""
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


app.include_router(tests.router)
app.include_router(review.router)
