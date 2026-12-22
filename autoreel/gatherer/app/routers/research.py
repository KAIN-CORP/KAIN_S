"""Research endpoints: run the agent and fetch briefs."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.research import ChannelNotFoundError, run_research
from app.schemas import BriefRecordOut, ResearchRunRequest, ResearchRunResponse
from shared.db.models import BriefRecord, Channel

router = APIRouter(prefix="/api/v1/research", tags=["research"])


@router.post("/run", response_model=ResearchRunResponse)
async def start_research(
    payload: ResearchRunRequest,
    sync: bool = Query(default=False, description="Run inline instead of queueing a Celery task"),
    db: Session = Depends(get_db),
) -> ResearchRunResponse:
    """Queue (default) or run (``?sync=true``) research for one channel."""
    channel = db.get(Channel, payload.channel_id)
    if channel is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")

    if not sync:
        from app.tasks import research_channel

        task = research_channel.delay(str(payload.channel_id))
        return ResearchRunResponse(
            status="queued", channel_id=payload.channel_id, task_id=str(task.id)
        )

    try:
        result = await run_research(payload.channel_id, db)
    except ChannelNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found"
        ) from exc
    return ResearchRunResponse(**result.as_dict())


@router.get("/briefs/{brief_id}", response_model=BriefRecordOut)
def get_brief(brief_id: UUID, db: Session = Depends(get_db)) -> BriefRecordOut:
    """Fetch one persisted brief (its payload is the ``brief.json`` contract)."""
    record = db.get(BriefRecord, brief_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Brief not found")
    return BriefRecordOut.model_validate(record)
