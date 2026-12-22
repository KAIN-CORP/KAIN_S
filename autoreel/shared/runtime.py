"""Small runtime helpers shared by agent services.

Each agent is its own deployable service but they should not re-implement
logging, health checks or Celery configuration.
"""

from __future__ import annotations

from celery import Celery
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from shared.auth import InvalidTokenError, decode_access_token
from shared.config import get_settings
from shared.logging import configure_logging


def create_service_app(service: str, description: str = "") -> FastAPI:
    """FastAPI app with structured logging, CORS and a liveness probe."""
    settings = get_settings()
    configure_logging(service, settings.log_level)
    app = FastAPI(
        title=f"AutoReel {service.title()}",
        version="0.1.0",
        description=description or f"AutoReel {service} agent.",
    )
    # Auth is added first so CORS wraps it: even a 401 carries CORS headers and
    # the browser can surface the real status.
    if settings.require_service_auth:
        _install_auth_middleware(app, settings)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/healthz", tags=["health"])
    def healthz() -> dict[str, str]:
        return {"status": "ok", "service": service}

    return app


_PUBLIC_PATHS = {"/healthz", "/docs", "/redoc", "/openapi.json"}


def _install_auth_middleware(app: FastAPI, settings) -> None:
    """Require a valid AutoReel JWT on every non-public route."""

    @app.middleware("http")
    async def require_bearer_token(request: Request, call_next):
        path = request.url.path
        if path in _PUBLIC_PATHS or path.startswith("/docs/"):
            return await call_next(request)

        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token:
            return JSONResponse(
                {"detail": "Missing bearer token"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
        try:
            decode_access_token(
                token, secret=settings.jwt_secret, algorithm=settings.jwt_algorithm
            )
        except InvalidTokenError:
            return JSONResponse(
                {"detail": "Invalid or expired token"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
        return await call_next(request)


def create_celery_app(service: str, *, queue: str) -> Celery:
    """Celery app for one agent, listening on its own queue."""
    settings = get_settings()
    configure_logging(f"{service}-worker", settings.log_level)
    celery = Celery(service, broker=settings.redis_url, backend=settings.redis_url)
    celery.conf.update(
        task_default_queue=queue,
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="UTC",
        enable_utc=True,
        task_track_started=True,
        broker_connection_retry_on_startup=True,
        task_time_limit=60 * 45,
        task_soft_time_limit=60 * 40,
        task_acks_late=True,
        worker_prefetch_multiplier=1,
    )
    celery.autodiscover_tasks(["app"])
    return celery
