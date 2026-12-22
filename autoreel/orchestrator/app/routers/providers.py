"""Provider catalog and per-agent primary/fallback routing."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.constants import AGENTS
from app.db import get_db
from app.deps import require_owner
from app.schemas import ProviderConfigOut, ProviderConfigUpsert
from app.services.audit import record_audit
from shared.db.models import AgentProviderConfig, User
from shared.providers import ProviderCapability, provider_catalog

router = APIRouter(prefix="/api/v1/providers", tags=["providers"])


@router.get("", response_model=dict[str, list[str]])
def catalog(_owner: User = Depends(require_owner)) -> dict[str, list[str]]:
    """Registered adapters grouped by capability."""
    return provider_catalog()


@router.get("/configs", response_model=list[ProviderConfigOut])
def list_configs(
    db: Session = Depends(get_db), _owner: User = Depends(require_owner)
) -> list[AgentProviderConfig]:
    """Current routing table."""
    return list(
        db.scalars(select(AgentProviderConfig).order_by(AgentProviderConfig.agent, AgentProviderConfig.capability))
    )


@router.put("/configs/{agent}/{capability}", response_model=ProviderConfigOut)
def upsert_config(
    agent: str,
    capability: ProviderCapability,
    payload: ProviderConfigUpsert,
    db: Session = Depends(get_db),
    owner: User = Depends(require_owner),
) -> AgentProviderConfig:
    """Set the primary and fallback provider for one agent capability."""
    if agent not in AGENTS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unknown agent '{agent}'"
        )

    available = set(provider_catalog().get(capability.value, []))
    if payload.primary_provider not in available:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Provider '{payload.primary_provider}' does not support {capability.value}. "
            f"Available: {', '.join(sorted(available)) or 'none'}",
        )
    if payload.fallback_provider:
        if payload.fallback_provider not in available:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Fallback provider '{payload.fallback_provider}' does not support {capability.value}",
            )
        if payload.fallback_provider == payload.primary_provider:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Fallback provider must differ from the primary provider",
            )

    config = db.scalar(
        select(AgentProviderConfig).where(
            AgentProviderConfig.agent == agent, AgentProviderConfig.capability == capability
        )
    )
    if config is None:
        config = AgentProviderConfig(agent=agent, capability=capability)
        db.add(config)
    config.primary_provider = payload.primary_provider
    config.fallback_provider = payload.fallback_provider
    config.model = payload.model
    config.options = payload.options
    db.flush()

    record_audit(
        db,
        actor=str(owner.id),
        action="provider_config.upserted",
        entity_type="agent_provider_config",
        entity_id=config.id,
        details={
            "agent": agent,
            "capability": capability.value,
            "primary": payload.primary_provider,
            "fallback": payload.fallback_provider,
        },
    )
    db.commit()
    db.refresh(config)
    return config
