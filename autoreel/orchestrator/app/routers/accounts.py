"""Connected platform accounts (browser profile references and login state)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user, require_owner
from app.schemas import ConnectedAccountCreate, ConnectedAccountOut, ConnectedAccountUpdate
from app.services.audit import record_audit
from shared.db.base import utcnow
from shared.db.models import Channel, ConnectedAccount, User
from shared.schemas.common import Platform

router = APIRouter(prefix="/api/v1/accounts", tags=["accounts"])


@router.get("", response_model=list[ConnectedAccountOut])
def list_accounts(
    platform: Platform | None = Query(default=None),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> list[ConnectedAccount]:
    """All connected accounts (profile refs only -- never session cookies)."""
    stmt = select(ConnectedAccount).order_by(ConnectedAccount.platform, ConnectedAccount.profile_ref)
    if platform is not None:
        stmt = stmt.where(ConnectedAccount.platform == platform)
    return list(db.scalars(stmt))


@router.post("", response_model=ConnectedAccountOut, status_code=status.HTTP_201_CREATED)
def create_account(
    payload: ConnectedAccountCreate,
    db: Session = Depends(get_db),
    owner: User = Depends(require_owner),
) -> ConnectedAccount:
    """Register a browser profile / handle for a platform."""
    if payload.channel_id is not None and db.get(Channel, payload.channel_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")
    duplicate = db.scalar(
        select(ConnectedAccount).where(
            ConnectedAccount.platform == payload.platform,
            ConnectedAccount.profile_ref == payload.profile_ref,
        )
    )
    if duplicate is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Account already registered"
        )
    account = ConnectedAccount(**payload.model_dump())
    db.add(account)
    db.flush()
    record_audit(
        db,
        actor=str(owner.id),
        action="account.created",
        entity_type="connected_account",
        entity_id=account.id,
        details={
            "platform": account.platform.value,
            "profile_ref": account.profile_ref,
            "login_status": account.login_status.value,
        },
    )
    db.commit()
    db.refresh(account)
    return account


@router.patch("/{account_id}", response_model=ConnectedAccountOut)
def update_account(
    account_id: UUID,
    payload: ConnectedAccountUpdate,
    db: Session = Depends(get_db),
    owner: User = Depends(require_owner),
) -> ConnectedAccount:
    """Update the channel, profile ref or login status (e.g. after manual login)."""
    account = db.get(ConnectedAccount, account_id)
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")

    updates = payload.model_dump(exclude_unset=True)
    if "channel_id" in updates and updates["channel_id"] is not None:
        if db.get(Channel, updates["channel_id"]) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")
    for field, value in updates.items():
        setattr(account, field, value)
    if "login_status" in updates:
        account.last_checked_at = utcnow()

    record_audit(
        db,
        actor=str(owner.id),
        action="account.updated",
        entity_type="connected_account",
        entity_id=account.id,
        details={"fields": sorted(updates), "login_status": account.login_status.value},
    )
    db.commit()
    db.refresh(account)
    return account


@router.delete("/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(
    account_id: UUID,
    db: Session = Depends(get_db),
    owner: User = Depends(require_owner),
) -> None:
    """Remove a registered account (the browser profile on disk is untouched)."""
    account = db.get(ConnectedAccount, account_id)
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")
    db.delete(account)
    record_audit(
        db,
        actor=str(owner.id),
        action="account.deleted",
        entity_type="connected_account",
        entity_id=account.id,
        details={"platform": account.platform.value, "profile_ref": account.profile_ref},
    )
    db.commit()
