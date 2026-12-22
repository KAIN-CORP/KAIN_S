"""Read-only video library."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.schemas import VideoOut
from shared.db.models import User, Video

router = APIRouter(prefix="/api/v1/library", tags=["library"])


@router.get("", response_model=list[VideoOut])
def list_videos(
    channel_id: UUID | None = Query(default=None),
    job_id: UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> list[Video]:
    """Every produced video, newest first (metadata only)."""
    stmt = select(Video).order_by(Video.created_at.desc()).limit(limit).offset(offset)
    if channel_id is not None:
        stmt = stmt.where(Video.channel_id == channel_id)
    if job_id is not None:
        stmt = stmt.where(Video.job_id == job_id)
    return list(db.scalars(stmt))
