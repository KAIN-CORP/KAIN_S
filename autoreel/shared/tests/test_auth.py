"""Tests for password hashing and JWT helpers."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from shared.auth import (
    InvalidTokenError,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)

SECRET = "test-secret-that-is-long-enough-for-hs256"


def test_password_round_trip() -> None:
    encoded = hash_password("correct horse battery staple")
    assert encoded.startswith("pbkdf2_sha256$")
    assert verify_password("correct horse battery staple", encoded)
    assert not verify_password("wrong password", encoded)


def test_password_hashes_are_salted() -> None:
    assert hash_password("same-password") != hash_password("same-password")


def test_short_password_rejected() -> None:
    with pytest.raises(ValueError):
        hash_password("short")


def test_malformed_hash_returns_false() -> None:
    assert not verify_password("anything", "not-a-hash")
    assert not verify_password("anything", "md5$1$abc$def")


def test_token_round_trip() -> None:
    token = create_access_token(subject="user-1", role="owner", secret=SECRET)
    payload = decode_access_token(token, secret=SECRET)
    assert payload["sub"] == "user-1"
    assert payload["role"] == "owner"
    assert payload["type"] == "access"


def test_expired_token_rejected() -> None:
    past = datetime.now(timezone.utc) - timedelta(hours=2)
    token = create_access_token(
        subject="user-1", role="owner", secret=SECRET, expires_minutes=1, now=past
    )
    with pytest.raises(InvalidTokenError):
        decode_access_token(token, secret=SECRET)


def test_wrong_secret_rejected() -> None:
    token = create_access_token(subject="user-1", role="owner", secret=SECRET)
    with pytest.raises(InvalidTokenError):
        decode_access_token(token, secret="a-different-secret-that-is-also-long-enough")


def test_garbage_token_rejected() -> None:
    with pytest.raises(InvalidTokenError):
        decode_access_token("not.a.jwt", secret=SECRET)
