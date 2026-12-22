"""Idea listing endpoint."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.schemas import IdeaOut
from shared.db.models import Idea, IdeaStatus

router = APIRouter(prefix="/api/v1/ideas", tags=["ideas"])


@router.get("", response_model=list[IdeaOut])
def list_ideas(
    channel_id: UUID | None = Query(default=None),
    status_filter: IdeaStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[Idea]:
    """List ideas newest-first, optionally filtered by channel or status."""
    stmt = select(Idea).order_by(Idea.created_at.desc()).limit(limit).offset(offset)
    if channel_id is not None:
        stmt = stmt.where(Idea.channel_id == channel_id)
    if status_filter is not None:
        stmt = stmt.where(Idea.status == status_filter)
    return list(db.scalars(stmt))
