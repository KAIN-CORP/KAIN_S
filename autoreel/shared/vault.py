"""Secrets vault: AES-GCM encryption of provider API keys at rest.

The master key comes from ``AUTOREEL_MASTER_KEY`` (base64, 32 bytes). It is
never stored in the database, logged or returned by the API. The database keeps
ciphertext + nonce + key version so keys can be rotated later.
"""

from __future__ import annotations

import base64
import binascii
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from shared.config import Settings
from shared.crypto import decrypt_secret, encrypt_secret, key_from_b64
from shared.db.models import Secret


class VaultError(Exception):
    """Base vault failure."""


class VaultNotConfigured(VaultError):
    """AUTOREEL_MASTER_KEY is missing or malformed."""


class SecretNotFound(VaultError):
    """No stored secret for that provider/agent pair."""


def master_key_from_settings(settings: Settings) -> bytes:
    """Decode the configured master key or explain how to configure it."""
    if not settings.master_key:
        raise VaultNotConfigured(
            "AUTOREEL_MASTER_KEY is not set; generate one with "
            'python -c "import base64, os; print(base64.b64encode(os.urandom(32)).decode())"'
        )
    try:
        return key_from_b64(settings.master_key)
    except (ValueError, binascii.Error) as exc:
        raise VaultNotConfigured("AUTOREEL_MASTER_KEY must be base64-encoded 16/24/32 bytes") from exc


def upsert_secret(
    db: Session,
    *,
    provider: str,
    owner_agent: str,
    plaintext: str,
    master_key: bytes,
    key_version: int = 1,
) -> Secret:
    """Create or rotate the secret for ``(provider, owner_agent)``.

    The caller owns the transaction (commit/rollback).
    """
    if not plaintext.strip():
        raise ValueError("API key must not be empty")
    ciphertext, nonce = encrypt_secret(plaintext, master_key)
    secret = db.scalar(
        select(Secret).where(Secret.provider == provider, Secret.owner_agent == owner_agent)
    )
    if secret is None:
        secret = Secret(
            provider=provider,
            owner_agent=owner_agent,
            encrypted_value=ciphertext,
            nonce=nonce,
            key_version=key_version,
        )
        db.add(secret)
    else:
        secret.encrypted_value = ciphertext
        secret.nonce = nonce
        secret.key_version = key_version
        secret.rotated_at = datetime.now(timezone.utc)
    db.flush()
    return secret


def get_secret_plaintext(
    db: Session, *, provider: str, owner_agent: str, master_key: bytes
) -> str:
    """Decrypt a stored key. Raises :class:`SecretNotFound` if absent."""
    secret = db.scalar(
        select(Secret).where(Secret.provider == provider, Secret.owner_agent == owner_agent)
    )
    if secret is None:
        raise SecretNotFound(f"No secret stored for {provider}/{owner_agent}")
    return decrypt_secret(secret.encrypted_value, secret.nonce, master_key)


def delete_secret(db: Session, *, provider: str, owner_agent: str) -> bool:
    """Delete a stored key. Returns whether one existed."""
    secret = db.scalar(
        select(Secret).where(Secret.provider == provider, Secret.owner_agent == owner_agent)
    )
    if secret is None:
        return False
    db.delete(secret)
    return True


def mask_secret(value: str) -> str:
    """Display form: keep the last four characters only."""
    if len(value) <= 4:
        return "****"
    return f"****{value[-4:]}"
