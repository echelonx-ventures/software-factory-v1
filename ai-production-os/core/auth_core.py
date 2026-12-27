"""
Enterprise JWT authentication core.

Short-lived access tokens (15 min) + long-lived refresh tokens (7 days)
with refresh token rotation and argon2id password hashing.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import jwt
from passlib.hash import argon2

from auth.settings import ALGORITHM, SECRET_KEY

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.environ.get("ACCESS_TOKEN_EXPIRE_MINUTES", "15"))
REFRESH_TOKEN_EXPIRE_DAYS: int = int(os.environ.get("REFRESH_TOKEN_EXPIRE_DAYS", "7"))


# ---------------------------------------------------------------------------
# Password hashing (argon2id)
# ---------------------------------------------------------------------------

def hash_password(password: str) -> str:
    """Hash a password using argon2id."""
    return argon2.using(type="ID").hash(password)


def verify_password(password: str, hash: str) -> bool:
    """Verify a password against an argon2id hash."""
    return argon2.verify(password, hash)


# ---------------------------------------------------------------------------
# Token helpers
# ---------------------------------------------------------------------------

def _create_jwt(payload: dict, expires_delta: timedelta) -> str:
    """Create a JWT with the given payload and expiry."""
    to_encode = payload.copy()
    now = datetime.now(timezone.utc)
    to_encode.update({
        "iat": now,
        "exp": now + expires_delta,
    })
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def _decode_jwt(token: str) -> dict:
    """Decode and validate a JWT. Raises jwt.PyJWTError on failure."""
    return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])


# ---------------------------------------------------------------------------
# Access tokens (15 min)
# ---------------------------------------------------------------------------

def create_access_token(user_id: str, org_id: Optional[str] = None, mfa_verified: bool = False) -> str:
    """
    Create a short-lived access token (15 minutes).

    Args:
        user_id: The user's UUID.
        org_id: Optional organization context for multi-tenant access.
        mfa_verified: Whether MFA has been verified for this session.
    """
    payload: dict[str, Any] = {
        "sub": user_id,
        "type": "access",
        "mfa_verified": mfa_verified,
    }
    if org_id is not None:
        payload["org_id"] = org_id
    return _create_jwt(payload, timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))


def verify_token(token: str, expected_type: str = "access") -> dict:
    """
    Verify a JWT of the expected type and return its payload.

    Returns:
        dict with at least ``user_id`` (``sub``), ``mfa_verified``, and
        optionally ``org_id``.

    Raises:
        jwt.PyJWTError: If the token is invalid or expired.
    """
    payload = _decode_jwt(token)
    if payload.get("type") != expected_type:
        raise jwt.InvalidTokenError(f"Invalid token type: expected '{expected_type}'")
    # Map ``sub`` to ``user_id`` for convenience
    payload["user_id"] = payload.get("sub")
    return payload


# ---------------------------------------------------------------------------
# Refresh tokens (7 days) with rotation
# ---------------------------------------------------------------------------

def hash_token(token: str) -> str:
    """SHA-256 hash of a token for safe DB storage."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_refresh_token(user_id: str) -> tuple[str, dict]:
    """
    Create a long-lived refresh token.

    Returns:
        Tuple of (raw_token_string, db_record_dict) where the dict contains
        fields to persist in the ``refresh_tokens`` table.
    """
    raw_token = secrets.token_urlsafe(64)
    jti = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)

    record = {
        "user_id": user_id,
        "token_hash": hash_token(raw_token),
        "jti": jti,
        "expires_at": expires_at,
    }
    return raw_token, record


def refresh_access_token(
    refresh_token: str,
    *,
    old_record: dict,
    org_id: Optional[str] = None,
) -> tuple[str, dict, str]:
    """
    Rotate a refresh token: invalidate the old one, issue a new one.

    Args:
        refresh_token: The raw refresh token string from the client.
        old_record: The database record for the old refresh token
                     (must contain ``jti`` and ``token_hash``).

    Returns:
        Tuple of (new_access_token, new_refresh_record_dict, new_raw_refresh_token).

    Raises:
        jwt.PyJWTError: If the provided refresh token does not match the stored hash.
    """
    provided_hash = hash_token(refresh_token)
    if provided_hash != old_record["token_hash"]:
        raise jwt.InvalidTokenError("Refresh token hash mismatch — possible token reuse detected")

    old_jti = old_record["jti"]
    user_id = old_record["user_id"]

    # Generate new tokens
    new_raw_token, new_record = create_refresh_token(user_id)
    new_record["replaced_by"] = None  # will be set after insert
    new_access = create_access_token(user_id, org_id=org_id)

    # Mark old token as revoked and replaced
    old_record["revoked"] = True
    old_record["revoked_at"] = datetime.now(timezone.utc)
    old_record["replaced_by"] = new_record["jti"]

    return new_access, new_record, new_raw_token


def revoke_refresh_token(token: str) -> dict:
    """
    Prepare revocation metadata for a refresh token.

    Returns a dict with revocation fields to update on the DB record.
    """
    return {
        "revoked": True,
        "revoked_at": datetime.now(timezone.utc),
    }


# ---------------------------------------------------------------------------
# Pending tokens (MFA flow — single-use, very short-lived)
# ---------------------------------------------------------------------------

def create_pending_token(user_id: str) -> str:
    """
    Create a short-lived, single-use pending token for the MFA flow.

    This token is issued before MFA verification and exchanged for a full
    access token once MFA succeeds.  Valid for 2 minutes only.
    """
    payload: dict[str, Any] = {
        "sub": user_id,
        "type": "pending",
        "mfa_verified": False,
    }
    return _create_jwt(payload, timedelta(minutes=2))
