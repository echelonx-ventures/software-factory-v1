"""
Enhanced authentication middleware.

Supports MFA-bypass for access tokens only after MFA has been verified,
org_id extraction from JWT, and device/session tracking via request headers.

Compatible with the original simple JWT auth but adds enterprise features:
- MFA verification check
- org_id extraction from JWT claims
- Device/session tracking headers
"""

from __future__ import annotations

import os
from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt

from .settings import ALGORITHM, SECRET_KEY

security = HTTPBearer(auto_error=False)


async def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
) -> dict:
    """
    FastAPI dependency that extracts and validates the JWT from the
    Authorization header.  Returns a dict with ``user_id``, ``org_id``,
    and ``mfa_verified``.

    Raises 401 when the token is missing or invalid.

    Additionally extracts device/session info from request headers and
    stores them on ``request.state`` for downstream use.
    """
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = jwt.decode(credentials.credentials, SECRET_KEY, algorithms=[ALGORITHM])
        user_id: Optional[str] = payload.get("sub")
        if user_id is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token: missing subject",
            )

        # Pre-MFA ("pending") and refresh tokens must never grant API access
        if payload.get("type") != "access":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token type",
                headers={"WWW-Authenticate": "Bearer"},
            )

        # Extract org_id and MFA status from token claims
        org_id: Optional[str] = payload.get("org_id")
        mfa_verified: bool = payload.get("mfa_verified", False)
        token_type: str = payload.get("type", "access")

        user_info = {
            "user_id": user_id,
            "org_id": org_id,
            "mfa_verified": mfa_verified,
            "token_type": token_type,
            **payload,
        }

        # Extract device/session tracking headers and store on request.state
        # These are used by session management for activity tracking
        request.state.user_id = user_id
        request.state.org_id = org_id
        request.state.device = request.headers.get("X-Device", "Unknown")
        request.state.ip_address = _get_client_ip(request)
        request.state.user_agent = request.headers.get("User-Agent", "unknown")

        return user_info

    except JWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


async def require_mfa_verified(
    user: dict = Depends(get_current_user),
) -> dict:
    """
    Dependency that requires MFA to have been verified on the access token.

    Use this for sensitive endpoints that require multi-factor authentication.

    Usage:
        @app.post("/sensitive")
        async def sensitive_endpoint(user: dict = Depends(require_mfa_verified)):
            ...
    """
    if not user.get("mfa_verified"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This endpoint requires multi-factor authentication",
        )
    return user


def _get_client_ip(request: Request) -> str:
    """Extract client IP from request, respecting X-Forwarded-For."""
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client:
        return request.client.host or "unknown"
    return "unknown"


# ---------------------------------------------------------------------------
# Optional: Bypass for development/testing (remove in production)
# ---------------------------------------------------------------------------
DEV_MODE: bool = os.environ.get("AUTH_DEV_MODE", "false").lower() == "true"


async def get_current_user_or_dev(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
) -> dict:
    """
    Like ``get_current_user`` but falls back to a dev user when
    AUTH_DEV_MODE=true and no token is provided.

    ONLY use in development — never in production.
    """
    if credentials is None and DEV_MODE:
        request.state.user_id = "dev-user-id"
        request.state.org_id = "dev-org-id"
        request.state.device = "dev"
        request.state.ip_address = "127.0.0.1"
        request.state.user_agent = "dev"
        return {
            "user_id": "dev-user-id",
            "org_id": "dev-org-id",
            "mfa_verified": True,
            "token_type": "access",
        }
    return await get_current_user(request, credentials)
