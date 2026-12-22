"""Tests for the AES-GCM secrets vault."""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from shared.crypto import generate_key
from shared.db.base import Base
from shared.db.session import make_engine, make_session_factory
from shared.vault import (
    SecretNotFound,
    VaultNotConfigured,
    delete_secret,
    get_secret_plaintext,
    mask_secret,
    master_key_from_settings,
    upsert_secret,
)
from shared.config import Settings


@pytest.fixture()
def db() -> Session:
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = make_session_factory(engine)()
    yield session
    session.close()
    engine.dispose()


def test_store_and_load(db: Session) -> None:
    key = generate_key()
    secret = upsert_secret(
        db, provider="openai", owner_agent="creator", plaintext="sk-live-1234", master_key=key
    )
    db.commit()
    assert b"sk-live-1234" not in secret.encrypted_value
    assert get_secret_plaintext(db, provider="openai", owner_agent="creator", master_key=key) == "sk-live-1234"


def test_rotation_replaces_ciphertext(db: Session) -> None:
    key = generate_key()
    first = upsert_secret(db, provider="openai", owner_agent="creator", plaintext="old-key", master_key=key)
    db.commit()
    old_ciphertext = first.encrypted_value
    rotated = upsert_secret(db, provider="openai", owner_agent="creator", plaintext="new-key", master_key=key)
    db.commit()
    assert rotated.id == first.id
    assert rotated.encrypted_value != old_ciphertext
    assert rotated.rotated_at is not None
    assert get_secret_plaintext(db, provider="openai", owner_agent="creator", master_key=key) == "new-key"


def test_missing_secret_raises(db: Session) -> None:
    with pytest.raises(SecretNotFound):
        get_secret_plaintext(db, provider="openai", owner_agent="creator", master_key=generate_key())


def test_delete(db: Session) -> None:
    key = generate_key()
    upsert_secret(db, provider="openai", owner_agent="creator", plaintext="key", master_key=key)
    db.commit()
    assert delete_secret(db, provider="openai", owner_agent="creator") is True
    db.commit()
    assert delete_secret(db, provider="openai", owner_agent="creator") is False


def test_empty_key_rejected(db: Session) -> None:
    with pytest.raises(ValueError):
        upsert_secret(db, provider="openai", owner_agent="creator", plaintext="  ", master_key=generate_key())


def test_master_key_configuration() -> None:
    with pytest.raises(VaultNotConfigured, match="AUTOREEL_MASTER_KEY"):
        master_key_from_settings(Settings(master_key=None))
    with pytest.raises(VaultNotConfigured):
        master_key_from_settings(Settings(master_key="not-base64!!"))


def test_mask_secret() -> None:
    assert mask_secret("sk-live-1234") == "****1234"
    assert mask_secret("abc") == "****"
