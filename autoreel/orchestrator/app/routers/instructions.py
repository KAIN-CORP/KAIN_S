"""Daily instructions: the owner's steering note for the Gatherer."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user, require_owner
from app.schemas import DailyInstructionCreate, DailyInstructionOut
from app.services.audit import record_audit
from shared.db.base import utcnow
from shared.db.models import Channel, DailyInstruction, User

router = APIRouter(prefix="/api/v1/instructions", tags=["instructions"])


@router.get("", response_model=list[DailyInstructionOut])
def list_instructions(
    on_date: date | None = Query(default=None, alias="date"),
    channel_id: UUID | None = Query(default=None),
    active_only: bool = Query(default=True),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> list[DailyInstruction]:
    """Instructions filtered by day/channel (newest first)."""
    stmt = (
        select(DailyInstruction)
        .order_by(DailyInstruction.instruction_date.desc(), DailyInstruction.created_at.desc())
        .limit(limit)
    )
    if on_date is not None:
        stmt = stmt.where(DailyInstruction.instruction_date == on_date)
    if channel_id is not None:
        stmt = stmt.where(DailyInstruction.channel_id == channel_id)
    if active_only:
        stmt = stmt.where(DailyInstruction.is_active.is_(True))
    return list(db.scalars(stmt))


@router.post("", response_model=DailyInstructionOut, status_code=status.HTTP_201_CREATED)
def create_instruction(
    payload: DailyInstructionCreate,
    db: Session = Depends(get_db),
    owner: User = Depends(require_owner),
) -> DailyInstruction:
    """Add an instruction (today by default) for one channel or all channels."""
    if payload.channel_id is not None and db.get(Channel, payload.channel_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")
    instruction = DailyInstruction(
        content=payload.content.strip(),
        channel_id=payload.channel_id,
        instruction_date=payload.instruction_date or utcnow().date(),
        created_by=owner.id,
    )
    db.add(instruction)
    db.flush()
    record_audit(
        db,
        actor=str(owner.id),
        action="instruction.created",
        entity_type="daily_instruction",
        entity_id=instruction.id,
        details={
            "channel_id": str(instruction.channel_id) if instruction.channel_id else None,
            "instruction_date": instruction.instruction_date.isoformat(),
        },
    )
    db.commit()
    db.refresh(instruction)
    return instruction


@router.delete("/{instruction_id}", status_code=status.HTTP_204_NO_CONTENT)
def deactivate_instruction(
    instruction_id: UUID,
    db: Session = Depends(get_db),
    owner: User = Depends(require_owner),
) -> None:
    """Deactivate an instruction (kept in the audit trail)."""
    instruction = db.get(DailyInstruction, instruction_id)
    if instruction is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Instruction not found")
    instruction.is_active = False
    record_audit(
        db,
        actor=str(owner.id),
        action="instruction.deactivated",
        entity_type="daily_instruction",
        entity_id=instruction.id,
        details={"instruction_date": instruction.instruction_date.isoformat()},
    )
    db.commit()
