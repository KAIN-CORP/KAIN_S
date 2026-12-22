"""Analytics HTTP API routers."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from app.collector import collect_snapshots, parse_windows
from app.config import AnalyticsSettings, get_analytics_settings
from app.db import get_db
from app.insights import build_channel_insights
from app.report import build_weekly_report, render_markdown
from app.sources.registry import build_source
from app.tasks import collect_tick
from shared.db.models import Channel

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])


@router.post("/collect")
def collect(
    sync: bool = False,
    db: Session = Depends(get_db),
    settings: AnalyticsSettings = Depends(get_analytics_settings),
) -> dict[str, object]:
    """Collect due snapshots now (``?sync=true``) or enqueue the Celery tick."""
    if not sync:
        try:
            task = collect_tick.delay()
        except Exception as exc:  # noqa: BLE001 - broker may be down
            raise HTTPException(
                status_code=503, detail=f"Analytics queue unavailable: {exc}"
            ) from exc
        return {"queued": True, "task_id": task.id}

    result = collect_snapshots(
        db,
        lambda platform: build_source(platform, settings=settings),
        windows=parse_windows(settings.window_names),
    )
    return {"queued": False, **result.as_dict()}


@router.get("/channels/{channel_id}/insights")
def channel_insights(channel_id: UUID, db: Session = Depends(get_db)):
    """Learning-loop payload for one channel (also written to handoff storage)."""
    if db.get(Channel, channel_id) is None:
        raise HTTPException(status_code=404, detail="Channel not found")
    return build_channel_insights(db, channel_id)


@router.get("/weekly-report")
def weekly_report(
    format: str = Query(default="json", pattern="^(json|md|markdown)$"),
    db: Session = Depends(get_db),
):
    """Weekly report as JSON (default) or Markdown."""
    report = build_weekly_report(db)
    if format != "json":
        return PlainTextResponse(render_markdown(report))
    return report
