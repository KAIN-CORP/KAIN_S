"""Secrets vault API. Keys go in, only metadata comes out."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import require_owner
from app.schemas import SecretOut, SecretUpsert, SecretValidation
from app.services.audit import record_audit
from shared.config import Settings, get_settings
from shared.db.models import Secret, User
from shared.providers import (
    ProviderCapability,
    ProviderError,
    UnknownProvider,
    build_provider,
)
from shared.vault import (
    SecretNotFound,
    VaultNotConfigured,
    delete_secret,
    get_secret_plaintext,
    master_key_from_settings,
    upsert_secret,
)

router = APIRouter(prefix="/api/v1/secrets", tags=["secrets"])


def _master_key(settings: Settings) -> bytes:
    try:
        return master_key_from_settings(settings)
    except VaultNotConfigured as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc


@router.get("", response_model=list[SecretOut])
def list_secrets(
    db: Session = Depends(get_db), _owner: User = Depends(require_owner)
) -> list[Secret]:
    """Metadata for every stored key (never the key itself)."""
    return list(db.scalars(select(Secret).order_by(Secret.owner_agent, Secret.provider)))


@router.put("/{provider}/{owner_agent}", response_model=SecretOut)
def put_secret(
    provider: str,
    owner_agent: str,
    payload: SecretUpsert,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    owner: User = Depends(require_owner),
) -> Secret:
    """Store or rotate a provider key."""
    master_key = _master_key(settings)
    secret = upsert_secret(
        db,
        provider=provider,
        owner_agent=owner_agent,
        plaintext=payload.api_key,
        master_key=master_key,
        key_version=settings.secrets_key_version,
    )
    record_audit(
        db,
        actor=str(owner.id),
        action="secret.upserted",
        entity_type="secret",
        entity_id=secret.id,
        details={
            "provider": provider,
            "owner_agent": owner_agent,
            "key_version": secret.key_version,
            "rotated": secret.rotated_at is not None,
        },
    )
    db.commit()
    db.refresh(secret)
    return secret


@router.delete("/{provider}/{owner_agent}", status_code=status.HTTP_204_NO_CONTENT)
def remove_secret(
    provider: str,
    owner_agent: str,
    db: Session = Depends(get_db),
    owner: User = Depends(require_owner),
) -> None:
    """Delete a stored key."""
    if not delete_secret(db, provider=provider, owner_agent=owner_agent):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Secret not found")
    record_audit(
        db,
        actor=str(owner.id),
        action="secret.deleted",
        entity_type="secret",
        entity_id=f"{provider}:{owner_agent}",
        details={"provider": provider, "owner_agent": owner_agent},
    )
    db.commit()


@router.post("/{provider}/{owner_agent}/validate", response_model=SecretValidation)
async def validate_secret(
    provider: str,
    owner_agent: str,
    capability: ProviderCapability = Query(...),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    owner: User = Depends(require_owner),
) -> SecretValidation:
    """Decrypt the key and perform a cheap live check with the adapter."""
    master_key = _master_key(settings)
    try:
        plaintext = get_secret_plaintext(
            db, provider=provider, owner_agent=owner_agent, master_key=master_key
        )
    except SecretNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    try:
        adapter = build_provider(
            provider,
            capability,
            api_key=plaintext,
            timeout=settings.provider_timeout_seconds,
        )
    except UnknownProvider as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    error: str | None = None
    try:
        valid = await adapter.validate_key()
    except ProviderError as exc:
        valid = False
        error = str(exc)

    record_audit(
        db,
        actor=str(owner.id),
        action="secret.validated",
        entity_type="secret",
        entity_id=f"{provider}:{owner_agent}",
        details={"provider": provider, "capability": capability.value, "valid": valid},
    )
    db.commit()
    return SecretValidation(valid=valid, provider=provider, capability=capability, error=error)
