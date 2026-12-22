"""Channel management, including pause/resume."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user, require_owner
from app.schemas import ChannelCreate, ChannelOut, ChannelUpdate
from app.services.audit import record_audit
from shared.db.models import Channel, User

router = APIRouter(prefix="/api/v1/channels", tags=["channels"])


@router.get("", response_model=list[ChannelOut])
def list_channels(
    db: Session = Depends(get_db), _user: User = Depends(get_current_user)
) -> list[Channel]:
    """Every channel, alphabetical."""
    return list(db.scalars(select(Channel).order_by(Channel.name)))


@router.post("", response_model=ChannelOut, status_code=status.HTTP_201_CREATED)
def create_channel(
    payload: ChannelCreate,
    db: Session = Depends(get_db),
    owner: User = Depends(require_owner),
) -> Channel:
    """Create a channel profile."""
    if db.scalar(select(Channel).where(Channel.name == payload.name)) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Channel name exists")
    channel = Channel(**payload.model_dump())
    db.add(channel)
    db.flush()
    record_audit(
        db,
        actor=str(owner.id),
        action="channel.created",
        entity_type="channel",
        entity_id=channel.id,
        details={"name": channel.name, "niche": channel.niche},
    )
    db.commit()
    db.refresh(channel)
    return channel


@router.get("/{channel_id}", response_model=ChannelOut)
def get_channel(
    channel_id: UUID,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Channel:
    channel = db.get(Channel, channel_id)
    if channel is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")
    return channel


@router.patch("/{channel_id}", response_model=ChannelOut)
def update_channel(
    channel_id: UUID,
    payload: ChannelUpdate,
    db: Session = Depends(get_db),
    owner: User = Depends(require_owner),
) -> Channel:
    """Update settings or pause/resume a channel with ``is_active``."""
    channel = db.get(Channel, channel_id)
    if channel is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")

    updates = payload.model_dump(exclude_unset=True)
    if "name" in updates:
        duplicate = db.scalar(
            select(Channel).where(Channel.name == updates["name"], Channel.id != channel_id)
        )
        if duplicate is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Channel name exists")
    for field, value in updates.items():
        setattr(channel, field, value)

    record_audit(
        db,
        actor=str(owner.id),
        action="channel.updated",
        entity_type="channel",
        entity_id=channel.id,
        details={"fields": sorted(updates), "is_active": channel.is_active},
    )
    db.commit()
    db.refresh(channel)
    return channel
