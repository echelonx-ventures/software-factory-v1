"""
Authentication API v1 for AI Production OS.

Routes:
- POST /api/v1/auth/login       - authenticate and get JWT
- POST /api/v1/auth/refresh     - refresh a JWT token
- POST /api/v1/auth/logout      - invalidate a session
- GET  /api/v1/auth/me          - get current user info
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from pydantic import BaseModel, Field

from auth.auth_middleware import SECRET_KEY, ALGORITHM, security

router = APIRouter(prefix="/auth", tags=["v1-auth"])


# ---------------------------------------------------------------------------
# Request/Response models
# ---------------------------------------------------------------------------


class LoginRequest(BaseModel):
    """Login request body."""

    username: str = Field(..., min_length=1, description="User email or username")
    password: str = Field(..., min_length=1, description="User password")

    model_config = {
        "json_schema_extra": {
            "examples": [
                {"username": "user@example.com", "password": "secure-password"}
            ]
        }
    }


class TokenResponse(BaseModel):
    """Token response body."""

    access_token: str = Field(..., description="JWT access token")
    refresh_token: str = Field(..., description="JWT refresh token")
    token_type: str = Field("bearer", description="Token type (always 'bearer')")
    expires_in: int = Field(..., description="Token expiry in seconds")

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "access_token": "eyJhbGciOiJIUzI1NiIs...",
                    "refresh_token": "eyJhbGciOiJIUzI1NiIs...",
                    "token_type": "bearer",
                    "expires_in": 3600,
                }
            ]
        }
    }


class RefreshRequest(BaseModel):
    """Refresh token request body."""

    refresh_token: str = Field(..., description="JWT refresh token")


class UserInfo(BaseModel):
    """User information response."""

    user_id: str = Field(..., description="User UUID")
    email: Optional[str] = Field(None, description="User email")
    name: Optional[str] = Field(None, description="User display name")
    org_id: Optional[str] = Field(None, description="Organization UUID")
    roles: list = Field(default_factory=list, description="User roles")


class LogoutResponse(BaseModel):
    """Logout response."""

    ok: bool = Field(True, description="Whether logout was successful")
    message: str = Field(..., description="Status message")


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.post("/login", response_model=TokenResponse)
async def login_v1(payload: LoginRequest) -> TokenResponse:
    """
    Authenticate with username/password and receive JWT tokens.

    Returns an access token (short-lived) and a refresh token (long-lived).
    Use the access token in the `Authorization: Bearer <token>` header
    for subsequent API requests.
    """
    # NOTE: In production, validate credentials against the user database.
    # This is a placeholder that generates tokens for any input.
    import datetime as _dt

    now = _dt.datetime.now(_dt.timezone.utc)
    access_exp = now + _dt.timedelta(hours=1)
    refresh_exp = now + _dt.timedelta(days=7)

    access_payload = {
        "sub": "user-placeholder",
        "email": payload.username,
        "exp": access_exp,
        "iat": now,
        "type": "access",
    }
    refresh_payload = {
        "sub": "user-placeholder",
        "exp": refresh_exp,
        "iat": now,
        "type": "refresh",
    }

    access_token = jwt.encode(access_payload, SECRET_KEY, algorithm=ALGORITHM)
    refresh_token = jwt.encode(refresh_payload, SECRET_KEY, algorithm=ALGORITHM)

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        expires_in=3600,
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh_token_v1(payload: RefreshRequest) -> TokenResponse:
    """
    Refresh an expired access token using a valid refresh token.

    The refresh token must not be expired and must have been issued
    by the same authentication system.
    """
    import datetime as _dt

    try:
        decode_payload = jwt.decode(payload.refresh_token, SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token",
        )

    if decode_payload.get("type") != "refresh":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token is not a refresh token",
        )

    now = _dt.datetime.now(_dt.timezone.utc)
    access_exp = now + _dt.timedelta(hours=1)

    new_access_payload = {
        "sub": decode_payload.get("sub", "user-placeholder"),
        "exp": access_exp,
        "iat": now,
        "type": "access",
    }

    new_access_token = jwt.encode(new_access_payload, SECRET_KEY, algorithm=ALGORITHM)

    return TokenResponse(
        access_token=new_access_token,
        refresh_token=payload.refresh_token,
        token_type="bearer",
        expires_in=3600,
    )


@router.post("/logout", response_model=LogoutResponse)
async def logout_v1(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
) -> LogoutResponse:
    """
    Invalidate the current session by revoking the access token.

    Send the access token in the Authorization header.
    The token will be added to the revocation list (if token blacklisting
    is enabled).
    """
    # NOTE: In production, add token to a revocation/blacklist store.
    return LogoutResponse(
        ok=True,
        message="Successfully logged out",
    )


@router.get("/me", response_model=UserInfo)
async def get_current_user_info(
    user: dict = Depends(lambda: {}),
):
    """
    Get the current authenticated user's information.

    Requires a valid Bearer token in the Authorization header.
    """
    from auth import get_current_user as gcu

    user = await gcu.__wrapped__()

    return UserInfo(
        user_id=user.get("user_id", "unknown"),
        email=user.get("email"),
        name=user.get("name"),
        org_id=user.get("org_id"),
        roles=user.get("roles", []),
    )
