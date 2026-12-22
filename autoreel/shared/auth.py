"""Password hashing and JWT helpers.

Passwords use PBKDF2-HMAC-SHA256 with a random per-user salt (stdlib only).
Tokens are short-lived HS256 JWTs carrying ``sub`` (user id), ``role`` and
``exp``. Services validate tokens with :func:`decode_access_token`.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

import jwt

_PASSWORD_ALGORITHM = "pbkdf2_sha256"
_PBKDF2_ITERATIONS = 600_000
_MIN_PASSWORD_LENGTH = 8


class InvalidTokenError(Exception):
    """Raised when a JWT is malformed, expired or of the wrong type."""


def hash_password(password: str) -> str:
    """Hash a plaintext password. Raises ``ValueError`` if it is too short."""
    if len(password) < _MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {_MIN_PASSWORD_LENGTH} characters")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return "$".join(
        (
            _PASSWORD_ALGORITHM,
            str(_PBKDF2_ITERATIONS),
            base64.b64encode(salt).decode("ascii"),
            base64.b64encode(digest).decode("ascii"),
        )
    )


def verify_password(password: str, encoded: str) -> bool:
    """Constant-time verification. Returns False for malformed hashes."""
    try:
        algorithm, iterations, salt_b64, digest_b64 = encoded.split("$")
        if algorithm != _PASSWORD_ALGORITHM:
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
        candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iterations))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(candidate, expected)


def create_access_token(
    *,
    subject: str,
    role: str,
    secret: str,
    algorithm: str = "HS256",
    expires_minutes: int = 60,
    now: datetime | None = None,
) -> str:
    """Create a signed access token for a user."""
    issued_at = now or datetime.now(timezone.utc)
    payload = {
        "sub": subject,
        "role": role,
        "type": "access",
        "iat": int(issued_at.timestamp()),
        "exp": int((issued_at + timedelta(minutes=expires_minutes)).timestamp()),
    }
    return jwt.encode(payload, secret, algorithm=algorithm)


def decode_access_token(token: str, *, secret: str, algorithm: str = "HS256") -> dict:
    """Validate and decode an access token.

    Raises:
        InvalidTokenError: Signature/expiry failure or wrong token type.
    """
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[algorithm],
            options={"require": ["exp", "sub", "iat"]},
        )
    except jwt.PyJWTError as exc:
        raise InvalidTokenError("Invalid or expired token") from exc
    if payload.get("type") != "access":
        raise InvalidTokenError("Not an access token")
    return payload
