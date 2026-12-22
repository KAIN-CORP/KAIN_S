"""AES-GCM helpers for encrypting provider keys at rest.

Ciphertext and nonce are stored in separate columns (``secrets.encrypted_value``
and ``secrets.nonce``). The master key comes from the deployment environment and
must never be committed or logged.
"""

from __future__ import annotations

import base64
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

NONCE_SIZE = 12


def generate_key() -> bytes:
    """Generate a fresh 256-bit AES key."""
    return AESGCM.generate_key(bit_length=256)


def key_from_b64(encoded: str) -> bytes:
    """Decode a base64-encoded AES key from configuration."""
    key = base64.b64decode(encoded)
    if len(key) not in (16, 24, 32):
        raise ValueError("AES key must be 16, 24 or 32 bytes")
    return key


def encrypt_secret(plaintext: str, key: bytes) -> tuple[bytes, bytes]:
    """Encrypt ``plaintext`` with AES-256-GCM.

    Returns:
        ``(ciphertext, nonce)`` -- store both; the nonce is not secret.
    """
    if len(key) not in (16, 24, 32):
        raise ValueError("AES key must be 16, 24 or 32 bytes")
    nonce = os.urandom(NONCE_SIZE)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), None)
    return ciphertext, nonce


def decrypt_secret(ciphertext: bytes, nonce: bytes, key: bytes) -> str:
    """Decrypt a value produced by :func:`encrypt_secret`.

    Raises:
        cryptography.exceptions.InvalidTag: Wrong key or tampered ciphertext.
    """
    return AESGCM(key).decrypt(nonce, ciphertext, None).decode("utf-8")
