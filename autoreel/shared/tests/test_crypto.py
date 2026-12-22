"""Tests for AES-GCM secret encryption."""

from __future__ import annotations

import pytest
from cryptography.exceptions import InvalidTag

from shared.crypto import decrypt_secret, encrypt_secret, generate_key


def test_round_trip() -> None:
    key = generate_key()
    ciphertext, nonce = encrypt_secret("sk-live-123456", key)
    assert b"sk-live-123456" not in ciphertext
    assert decrypt_secret(ciphertext, nonce, key) == "sk-live-123456"


def test_nonce_is_unique_per_encryption() -> None:
    key = generate_key()
    _, first_nonce = encrypt_secret("same", key)
    _, second_nonce = encrypt_secret("same", key)
    assert first_nonce != second_nonce


def test_tampered_ciphertext_fails() -> None:
    key = generate_key()
    ciphertext, nonce = encrypt_secret("secret", key)
    tampered = bytes([ciphertext[0] ^ 0xFF]) + ciphertext[1:]
    with pytest.raises(InvalidTag):
        decrypt_secret(tampered, nonce, key)


def test_wrong_key_fails() -> None:
    ciphertext, nonce = encrypt_secret("secret", generate_key())
    with pytest.raises(InvalidTag):
        decrypt_secret(ciphertext, nonce, generate_key())


def test_invalid_key_length_rejected() -> None:
    with pytest.raises(ValueError):
        encrypt_secret("secret", b"too-short")
