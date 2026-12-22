"""Kill switch endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user, require_owner
from app.schemas import KillSwitchState, KillSwitchUpdate
from app.services.control import get_kill_switch, set_kill_switch
from shared.db.models import User

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])


@router.get("/kill-switch", response_model=KillSwitchState)
def read_kill_switch(
    db: Session = Depends(get_db), _user: User = Depends(get_current_user)
) -> KillSwitchState:
    """Current global stop state (any authenticated user can see it)."""
    return KillSwitchState(**get_kill_switch(db))


@router.put("/kill-switch", response_model=KillSwitchState)
def update_kill_switch(
    payload: KillSwitchUpdate,
    db: Session = Depends(get_db),
    owner: User = Depends(require_owner),
) -> KillSwitchState:
    """Engage or release the global kill switch (owner only)."""
    return KillSwitchState(
        **set_kill_switch(db, engaged=payload.engaged, reason=payload.reason, actor=owner.id)
    )
