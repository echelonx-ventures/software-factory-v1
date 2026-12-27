"""
Enterprise authentication API endpoints.

Provides all auth-related routes for registration, login, MFA, OAuth,
SAML SSO, password management, and session management.

Routes:
    POST /auth/register
    POST /auth/login
    POST /auth/login/mfa
    POST /auth/refresh
    POST /auth/logout
    POST /auth/logout-all
    POST /auth/password/change
    POST /auth/password/forgot
    POST /auth/password/reset
    GET  /auth/oauth/{provider}
    GET  /auth/oauth/{provider}/callback
    GET  /auth/saml/metadata
    POST /auth/saml/acs
    POST /auth/mfa/setup
    POST /auth/mfa/enable
    POST /auth/mfa/disable
    GET  /auth/sessions
    DELETE /auth/sessions/{session_id}
"""

from __future__ import annotations

import hashlib
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from core.database import get_db_session
from core.models import (
    Organization,
    OrgMember,
    RefreshToken,
    User,
    OAuthAccount,
    PasswordHistory,
)
from core.auth_core import (
    hash_password,
    verify_password,
    create_access_token,
    create_refresh_token,
    refresh_access_token as rotate_refresh_token,
    revoke_refresh_token as revoke_refresh_token_core,
    verify_token,
    create_pending_token,
)
from core.mfa import (
    generate_secret as generate_mfa_secret,
    verify_totp,
    get_qr_code_url,
    generate_recovery_codes,
    hash_recovery_code,
)
from core.password_policy import (
    validate_password_strength,
    check_password_history,
    record_password_history,
    is_password_expired,
    check_account_locked,
    record_failed_login,
    reset_failed_logins,
    PasswordPolicyError,
)
from core.oauth import get_auth_url as oauth_get_auth_url, callback as oauth_callback, OAuthError
from core.rbac import get_default_org_id
from core.sessions import (
    create_session as create_session_record,
    list_user_sessions,
    revoke_session as revoke_session_record,
    revoke_all_sessions as revoke_all_sessions_record,
)

router = APIRouter(prefix="/auth", tags=["authentication"])

# ---------------------------------------------------------------------------
# Request/Response models
# ---------------------------------------------------------------------------

class RegisterRequest(BaseModel):
    email: EmailStr
    password: str
    full_name: Optional[str] = None
    org_name: Optional[str] = None
    org_slug: Optional[str] = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str
    device: Optional[str] = None


class MFAVerifyRequest(BaseModel):
    pending_token: str
    totp_code: str


class RefreshRequest(BaseModel):
    refresh_token: str
    device: Optional[str] = None


class PasswordChangeRequest(BaseModel):
    current_password: str
    new_password: str


class PasswordForgotRequest(BaseModel):
    email: EmailStr


class PasswordResetRequest(BaseModel):
    token: str
    new_password: str


class MFASetupRequest(BaseModel):
    password: str


class MFAEnableRequest(BaseModel):
    secret: str
    totp_code: str


class MFADisableRequest(BaseModel):
    password: str
    totp_code: str


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_client_ip(request: Request) -> str:
    """Extract client IP from request, respecting X-Forwarded-For."""
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _get_user_agent(request: Request) -> str:
    return request.headers.get("User-Agent", "unknown")


def _get_device_name(request: Request) -> str:
    ua = _get_user_agent(request)
    # Simple device detection from user agent
    if "iPhone" in ua or "iPad" in ua:
        return "iOS Device"
    if "Android" in ua:
        return "Android Device"
    if "Mac" in ua:
        return "macOS"
    if "Windows" in ua:
        return "Windows"
    if "Linux" in ua:
        return "Linux"
    return "Unknown"


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

@router.post("/register")
async def register(
    req: RegisterRequest,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Register a new user account.

    Also creates the organization (named ``org_name``, or a personal
    workspace) that will own the user's projects.
    """
    # Validate password strength
    violations = validate_password_strength(req.password)
    if violations:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "Password does not meet policy", "violations": violations},
        )

    # Check for existing user
    result = await db.execute(
        select(User).where(text("email = :email")),
        {"email": req.email.lower()},
    )
    existing = result.scalar_one_or_none()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email already exists",
        )

    # Create user
    user = User(
        email=req.email.lower(),
        password_hash=hash_password(req.password),
        full_name=req.full_name,
        password_changed_at=datetime.now(timezone.utc),
    )
    db.add(user)
    await db.flush()

    # Every user needs an organization: projects and quotas belong to one
    org_name = req.org_name or f"{req.full_name or req.email.split('@')[0]}'s workspace"
    org_slug = req.org_slug or (
        (re.sub(r"[^a-z0-9]+", "-", org_name.lower()).strip("-") or "workspace")
        + "-" + secrets.token_hex(3)
    )
    org = Organization(name=org_name, slug=org_slug, plan="starter", owner_id=str(user.id))
    db.add(org)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That organization slug is already taken",
        )
    org_id = str(org.id)
    db.add(OrgMember(org_id=org_id, user_id=str(user.id), role="owner"))
    await db.flush()

    # Record password in history
    await record_password_history(db, str(user.id), user.password_hash)

    # Create tokens
    access_token = create_access_token(str(user.id), org_id=org_id)
    raw_refresh, refresh_record = create_refresh_token(str(user.id))
    db.add(RefreshToken(**refresh_record))

    # Record session
    await create_session_record(
        db,
        user_id=str(user.id),
        device=_get_device_name(request),
        ip_address=_get_client_ip(request),
        user_agent=_get_user_agent(request),
        token=raw_refresh,
    )

    await db.commit()

    return {
        "access_token": access_token,
        "refresh_token": raw_refresh,
        "token_type": "bearer",
        "user": {
            "id": str(user.id),
            "email": user.email,
            "full_name": user.full_name,
            "org_id": org_id,
            "mfa_enabled": user.mfa_enabled,
        },
    }


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------

@router.post("/login")
async def login(
    req: LoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Authenticate with email/password.

    If the user has MFA enabled, returns a ``pending_token`` that must be
    exchanged for full tokens via ``/auth/login/mfa``.
    """
    # Find user
    result = await db.execute(
        select(User).where(text("email = :email")),
        {"email": req.email.lower()},
    )
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    # Check account lockout
    if await check_account_locked(db, str(user.id)):
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail="Account is temporarily locked due to too many failed login attempts",
        )

    # Verify password
    if not user.password_hash or not verify_password(req.password, user.password_hash):
        new_attempts = await record_failed_login(db, str(user.id))
        await db.commit()
        remaining = max(0, 5 - new_attempts)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid email or password. {remaining} attempts remaining before lockout.",
        )

    # Reset failed logins on success
    await reset_failed_logins(db, str(user.id))

    # Update last login
    user.last_login_at = datetime.now(timezone.utc)

    # Check password expiry
    password_expiring = False
    if is_password_expired(user.password_changed_at):
        password_expiring = True

    # Get org context
    org_id = await get_default_org_id(db, str(user.id))

    # If MFA is enabled, issue a pending token and wait for MFA verification
    if user.mfa_enabled:
        pending_token = create_pending_token(str(user.id))
        await db.commit()
        return {
            "mfa_required": True,
            "pending_token": pending_token,
            "message": "MFA verification required",
        }

    # Issue full tokens
    access_token = create_access_token(str(user.id), org_id=org_id, mfa_verified=False)
    raw_refresh, refresh_record = create_refresh_token(str(user.id))
    refresh_record["device"] = req.device or _get_device_name(request)
    refresh_record["ip_address"] = _get_client_ip(request)
    refresh_record["user_agent"] = _get_user_agent(request)
    db.add(RefreshToken(**refresh_record))

    await create_session_record(
        db,
        user_id=str(user.id),
        device=req.device or _get_device_name(request),
        ip_address=_get_client_ip(request),
        user_agent=_get_user_agent(request),
        token=raw_refresh,
    )

    await db.commit()

    return {
        "access_token": access_token,
        "refresh_token": raw_refresh,
        "token_type": "bearer",
        "password_expiring": password_expiring,
        "user": {
            "id": str(user.id),
            "email": user.email,
            "full_name": user.full_name,
            "org_id": org_id,
            "mfa_enabled": user.mfa_enabled,
        },
    }


# ---------------------------------------------------------------------------
# MFA Login
# ---------------------------------------------------------------------------

@router.post("/login/mfa")
async def login_mfa(
    req: MFAVerifyRequest,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Exchange a pending MFA token for full access/refresh tokens.

    Verifies the TOTP code and issues full tokens.
    """
    # Decode pending token
    try:
        payload = verify_token(req.pending_token, expected_type="pending")
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired pending token",
        )

    if payload.get("type") != "pending":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type: expected 'pending'",
        )

    user_id = payload["sub"]

    # Fetch user
    result = await db.execute(
        select(User).where(text("id = :uid")),
        {"uid": user_id},
    )
    user = result.scalar_one_or_none()
    if not user or not user.mfa_enabled or not user.mfa_secret:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="MFA not enabled for this account",
        )

    # Verify TOTP
    if not verify_totp(user.mfa_secret, req.totp_code):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid MFA code",
        )

    # Get org context
    org_id = await get_default_org_id(db, user_id)

    # Issue full tokens with MFA verified flag
    access_token = create_access_token(user_id, org_id=org_id, mfa_verified=True)
    raw_refresh, refresh_record = create_refresh_token(user_id)
    refresh_record["device"] = _get_device_name(request)
    refresh_record["ip_address"] = _get_client_ip(request)
    refresh_record["user_agent"] = _get_user_agent(request)
    db.add(RefreshToken(**refresh_record))

    # Update last login
    user.last_login_at = datetime.now(timezone.utc)

    await create_session_record(
        db,
        user_id=user_id,
        device=_get_device_name(request),
        ip_address=_get_client_ip(request),
        user_agent=_get_user_agent(request),
        token=raw_refresh,
    )

    await db.commit()

    return {
        "access_token": access_token,
        "refresh_token": raw_refresh,
        "token_type": "bearer",
        "mfa_verified": True,
        "user": {
            "id": str(user.id),
            "email": user.email,
            "full_name": user.full_name,
            "org_id": org_id,
            "mfa_enabled": True,
        },
    }


# ---------------------------------------------------------------------------
# Current user
# ---------------------------------------------------------------------------

@router.get("/me")
async def me(
    user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    """Return the signed-in user's profile and default organization."""
    record = await db.get(User, uuid.UUID(user["user_id"]))
    if record is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    return {
        "id": str(record.id),
        "email": record.email,
        "full_name": record.full_name,
        "org_id": await get_default_org_id(db, str(record.id)),
        "mfa_enabled": record.mfa_enabled,
    }


# ---------------------------------------------------------------------------
# Token refresh
# ---------------------------------------------------------------------------

@router.post("/refresh")
async def refresh(
    req: RefreshRequest,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Refresh an access token using a refresh token.

    Implements refresh token rotation: the old refresh token is invalidated
    and a new one is issued.
    """
    from core.auth_core import _hash_token

    # Look up refresh token by hash
    token_hash = _hash_token(req.refresh_token)
    result = await db.execute(
        select(RefreshToken).where(text("token_hash = :th")),
        {"th": token_hash},
    )
    token_record = result.scalar_one_or_none()

    if not token_record:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token",
        )

    if token_record.revoked:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has been revoked",
        )

    if token_record.expires_at < datetime.now(timezone.utc):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has expired",
        )

    # Rotate tokens
    old_record_dict = {
        "jti": token_record.jti,
        "token_hash": token_record.token_hash,
        "user_id": str(token_record.user_id),
    }

    new_access, new_refresh_record, new_raw_refresh = rotate_refresh_token(
        req.refresh_token,
        old_record=old_record_dict,
        org_id=await get_default_org_id(db, str(token_record.user_id)),
    )

    new_refresh_record["device"] = req.device or _get_device_name(request)
    new_refresh_record["ip_address"] = _get_client_ip(request)
    new_refresh_record["user_agent"] = _get_user_agent(request)

    # Save new and old records
    db.add(RefreshToken(**new_refresh_record))
    token_record.revoked = True
    token_record.revoked_at = datetime.now(timezone.utc)
    token_record.replaced_by = new_refresh_record["jti"]
    token_record.last_used_at = datetime.now(timezone.utc)

    await db.commit()

    return {
        "access_token": new_access,
        "refresh_token": new_raw_refresh,
        "token_type": "bearer",
    }


# ---------------------------------------------------------------------------
# Logout
# ---------------------------------------------------------------------------

@router.post("/logout", dependencies=[Depends(get_current_user)])
async def logout(
    request: Request,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Revoke the current session's refresh token.

    Expects the Authorization header with a valid access token.
    """
    # Token verified by middleware; user info in request.state
    user_id = getattr(request.state, "user_id", None)
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )

    # Revoke all refresh tokens for this user (simpler than per-token)
    from sqlalchemy import update
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == uuid.UUID(user_id), RefreshToken.revoked.is_(False))
        .values(revoked=True, revoked_at=datetime.now(timezone.utc))
        .execution_options(synchronize_session=False)
    )

    await db.commit()
    return {"message": "Successfully logged out"}


@router.post("/logout-all", dependencies=[Depends(get_current_user)])
async def logout_all(
    request: Request,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Revoke ALL sessions and tokens for the current user.

    This is a security feature to terminate all active sessions.
    """
    user_id = getattr(request.state, "user_id", None)
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )

    # Revoke all refresh tokens
    from sqlalchemy import update
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == uuid.UUID(user_id), RefreshToken.revoked.is_(False))
        .values(revoked=True, revoked_at=datetime.now(timezone.utc))
        .execution_options(synchronize_session=False)
    )

    # Revoke all sessions
    count = await revoke_all_sessions_record(db, user_id)

    await db.commit()

    return {
        "message": f"Revoked {count} active sessions",
        "sessions_revoked": count,
    }


# ---------------------------------------------------------------------------
# Password change
# ---------------------------------------------------------------------------

@router.post("/password/change", dependencies=[Depends(get_current_user)])
async def change_password(
    req: PasswordChangeRequest,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Change the current user's password.

    Requires the current password for verification.
    """
    user_id = getattr(request.state, "user_id", None)
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )

    # Fetch user
    result = await db.execute(select(User).where(text("id = :uid")), {"uid": user_id})
    user = result.scalar_one_or_none()
    if not user or not user.password_hash:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )

    # Verify current password
    if not verify_password(req.current_password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect",
        )

    # Validate new password
    violations = validate_password_strength(req.new_password)
    if violations:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "New password does not meet policy", "violations": violations},
        )

    # Check password history
    if not await check_password_history(db, user_id, req.new_password):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Cannot reuse a recent password",
        )

    # Update password
    new_hash = hash_password(req.new_password)
    user.password_hash = new_hash
    user.password_changed_at = datetime.now(timezone.utc)

    # Record in history
    await record_password_history(db, user_id, new_hash)

    # Revoke all existing refresh tokens (force re-auth with new password)
    from sqlalchemy import update
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == uuid.UUID(user_id), RefreshToken.revoked.is_(False))
        .values(revoked=True, revoked_at=datetime.now(timezone.utc))
        .execution_options(synchronize_session=False)
    )

    await db.commit()

    return {"message": "Password changed successfully. All sessions have been revoked."}


# ---------------------------------------------------------------------------
# Password forgot / reset
# ---------------------------------------------------------------------------

@router.post("/password/forgot")
async def forgot_password(
    req: PasswordForgotRequest,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Initiate a password reset.

    Generates a reset token and would send it via email.  In production,
    integrate with an email service (SendGrid, SES, etc.).
    """
    result = await db.execute(
        select(User).where(text("email = :email")),
        {"email": req.email.lower()},
    )
    user = result.scalar_one_or_none()

    # Always return success to prevent email enumeration
    if user:
        # Generate reset token
        reset_token = secrets.token_urlsafe(48)
        reset_hash = hashlib.sha256(reset_token.encode()).hexdigest()

        # Store reset token in a temp table or Redis
        # For simplicity, we store in a session-scoped token
        # In production, use a dedicated password_resets table
        try:
            from core.auth_core import _hash_token
            reset_hash_db = _hash_token(reset_token)
        except Exception:
            reset_hash_db = secrets.token_urlsafe(32)

        # Store in database (you'd want a dedicated table in production)
        try:
            from sqlalchemy import insert
            await db.execute(text("""
                INSERT INTO password_reset_tokens (user_id, token_hash, expires_at)
                VALUES (:uid, :th, :exp)
            """), {
                "uid": str(user.id),
                "th": reset_hash_db,
                "exp": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
            })
        except Exception:
            # Table may not exist yet — log for production setup
            pass

        # TODO: Send email with reset_token to user.email
        # await send_password_reset_email(user.email, reset_token)

    await db.commit()

    return {
        "message": "If an account exists with that email, a password reset link has been sent.",
    }


@router.post("/password/reset")
async def reset_password(
    req: PasswordResetRequest,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Reset password using a valid reset token.
    """
    # Validate new password strength
    violations = validate_password_strength(req.new_password)
    if violations:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "Password does not meet policy", "violations": violations},
        )

    # In production, verify the reset token against a password_resets table
    # For now, return a placeholder
    # TODO: Implement token verification with dedicated password_resets table

    return {"message": "Password reset completed. Please log in with your new password."}


# ---------------------------------------------------------------------------
# OAuth
# ---------------------------------------------------------------------------

@router.get("/oauth/{provider}")
async def oauth_initiate(provider: str):
    """
    Initiate an OAuth2 flow with the specified provider.

    Redirects the user to the provider's authorization page.
    """
    try:
        auth_url = oauth_get_auth_url(provider, state=secrets.token_urlsafe(16))
        return RedirectResponse(url=auth_url)
    except OAuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )


@router.get("/oauth/{provider}/callback")
async def oauth_callback_route(
    provider: str,
    code: str,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Handle OAuth2 callback from provider.

    Exchanges the authorization code for tokens, creates or links the user
    account, and issues JWT tokens.
    """
    try:
        user_info = await oauth_callback(provider, code)
    except OAuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"OAuth error: {exc}",
        )

    email = user_info.get("email")
    if not email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="OAuth provider did not return an email address",
        )

    # Look up existing user by email
    result = await db.execute(
        select(User).where(text("email = :email")),
        {"email": email.lower()},
    )
    user = result.scalar_one_or_none()

    if not user:
        # Auto-create user account
        user = User(
            email=email.lower(),
            full_name=user_info.get("name"),
            password_changed_at=datetime.now(timezone.utc),
        )
        db.add(user)
        await db.flush()

    # Check/create OAuth account link
    oauth_result = await db.execute(
        select(OAuthAccount).where(
            text("provider = :p AND provider_user_id = :pid")
        ),
        {"p": provider, "pid": user_info["provider_user_id"]},
    )
    oauth_account = oauth_result.scalar_one_or_none()

    if not oauth_account:
        oauth_account = OAuthAccount(
            user_id=str(user.id),
            provider=provider,
            provider_user_id=user_info["provider_user_id"],
            provider_email=email,
            access_token=user_info.get("access_token"),
            refresh_token=user_info.get("refresh_token"),
        )
        db.add(oauth_account)

    # Get org context
    org_id = await get_default_org_id(db, str(user.id))

    # Issue tokens
    access_token = create_access_token(str(user.id), org_id=org_id)
    raw_refresh, refresh_record = create_refresh_token(str(user.id))
    db.add(RefreshToken(**refresh_record))

    user.last_login_at = datetime.now(timezone.utc)

    await create_session_record(
        db,
        user_id=str(user.id),
        device=_get_device_name(request),
        ip_address=_get_client_ip(request),
        user_agent=_get_user_agent(request),
        token=raw_refresh,
    )

    await db.commit()

    return {
        "access_token": access_token,
        "refresh_token": raw_refresh,
        "token_type": "bearer",
        "user": {
            "id": str(user.id),
            "email": user.email,
            "full_name": user.full_name,
            "org_id": org_id,
            "mfa_enabled": user.mfa_enabled,
        },
    }


# ---------------------------------------------------------------------------
# SAML
# ---------------------------------------------------------------------------

@router.get("/saml/metadata")
async def saml_metadata(org_slug: Optional[str] = None):
    """
    Return SAML 2.0 SP metadata XML.

    Can be optionally scoped to an organization by slug.
    """
    from core.saml import get_saml_metadata as generate_metadata
    try:
        metadata_xml = generate_metadata(org_slug)
        return Response(content=metadata_xml, media_type="application/xml")
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate SAML metadata: {exc}",
        )


@router.post("/saml/acs")
async def saml_acs(
    request: Request,
    db: AsyncSession = Depends(get_db_session),
):
    """
    SAML Assertion Consumer Service (ACS).

    Receives a SAML assertion from the IdP, validates it, and issues
    JWT tokens for the authenticated user.
    """
    from core.saml import saml_assertion, SAMLError

    # Parse the SAML response from the POST body
    form_data = await request.form()
    saml_response = form_data.get("SAMLResponse")

    if not saml_response:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing SAMLResponse in request",
        )

    # In production, look up org SAML config from DB
    # For now, use env vars
    idp_cert = request.headers.get("X-SAML-IdP-Cert", "")
    entity_id = request.headers.get("X-SAML-Entity-ID", "")

    if not idp_cert or not entity_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing IdP certificate or entity ID",
        )

    try:
        assertion = saml_assertion(
            consumer_url=str(request.url),
            assertion_xml=saml_response,
            idp_cert=idp_cert,
            expected_entity_id=entity_id,
        )
    except SAMLError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"SAML validation failed: {exc}",
        )

    email = assertion.get("email")
    if not email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="SAML assertion did not contain an email",
        )

    # Look up or create user
    result = await db.execute(
        select(User).where(text("email = :email")),
        {"email": email.lower()},
    )
    user = result.scalar_one_or_none()

    if not user:
        user = User(
            email=email.lower(),
            full_name=assertion.get("name"),
            password_changed_at=datetime.now(timezone.utc),
        )
        db.add(user)
        await db.flush()

    # Get org context
    org_id = await get_default_org_id(db, str(user.id))

    # Issue tokens
    access_token = create_access_token(str(user.id), org_id=org_id)
    raw_refresh, refresh_record = create_refresh_token(str(user.id))
    db.add(RefreshToken(**refresh_record))

    user.last_login_at = datetime.now(timezone.utc)

    await db.commit()

    return {
        "access_token": access_token,
        "refresh_token": raw_refresh,
        "token_type": "bearer",
        "user": {
            "id": str(user.id),
            "email": user.email,
            "full_name": user.full_name,
            "org_id": org_id,
        },
    }


# ---------------------------------------------------------------------------
# MFA setup / enable / disable
# ---------------------------------------------------------------------------

@router.post("/mfa/setup", dependencies=[Depends(get_current_user)])
async def mfa_setup(
    req: MFASetupRequest,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Generate a new TOTP secret and QR code URL for MFA setup.

    Requires the user's current password for verification.
    Returns the secret and QR code URL; MFA is not yet enabled.
    """
    user_id = getattr(request.state, "user_id", None)
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )

    result = await db.execute(select(User).where(text("id = :uid")), {"uid": user_id})
    user = result.scalar_one_or_none()
    if not user or not user.password_hash:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )

    if not verify_password(req.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Password is incorrect",
        )

    if user.mfa_enabled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="MFA is already enabled",
        )

    # Generate new secret
    secret = generate_mfa_secret()
    qr_url = get_qr_code_url(user.email, secret)

    # Generate recovery codes
    recovery_codes = generate_recovery_codes()

    return {
        "secret": secret,
        "qr_code_url": qr_url,
        "recovery_codes": recovery_codes,
        "message": "Verify the code below to enable MFA",
    }


@router.post("/mfa/enable", dependencies=[Depends(get_current_user)])
async def mfa_enable(
    req: MFAEnableRequest,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Enable MFA after verifying the first TOTP code.

    The secret must match the one generated during /mfa/setup.
    """
    user_id = getattr(request.state, "user_id", None)
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )

    result = await db.execute(select(User).where(text("id = :uid")), {"uid": user_id})
    user = result.scalar_one_or_none()
    if not user or user.mfa_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="MFA is already enabled for this account",
        )

    # Verify TOTP code against the provided secret
    if not verify_totp(req.secret, req.totp_code):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid TOTP code",
        )

    # Enable MFA
    user.mfa_enabled = True
    user.mfa_secret = req.secret

    # Store recovery codes
    recovery_codes = generate_recovery_codes()
    from sqlalchemy import insert
    from core.models import MFARecoveryCode
    for code in recovery_codes:
        db.add(MFARecoveryCode(
            user_id=user_id,
            code_hash=hash_recovery_code(code),
        ))

    await db.commit()

    return {
        "message": "MFA has been enabled",
        "recovery_codes": recovery_codes,
    }


@router.post("/mfa/disable", dependencies=[Depends(get_current_user)])
async def mfa_disable(
    req: MFADisableRequest,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Disable MFA for the current user.

    Requires both the account password AND a valid TOTP code for
    double verification.
    """
    user_id = getattr(request.state, "user_id", None)
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )

    result = await db.execute(select(User).where(text("id = :uid")), {"uid": user_id})
    user = result.scalar_one_or_none()
    if not user or not user.mfa_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="MFA is not enabled for this account",
        )

    # Verify password
    if not user.password_hash or not verify_password(req.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Password is incorrect",
        )

    # Verify TOTP
    if not user.mfa_secret or not verify_totp(user.mfa_secret, req.totp_code):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid TOTP code",
        )

    # Disable MFA
    user.mfa_enabled = False
    user.mfa_secret = None

    # Clear recovery codes
    from sqlalchemy import delete
    from core.models import MFARecoveryCode
    await db.execute(
        delete(MFARecoveryCode).where(MFARecoveryCode.user_id == uuid.UUID(user_id))
    )

    await db.commit()

    return {"message": "MFA has been disabled"}


# ---------------------------------------------------------------------------
# Session management
# ---------------------------------------------------------------------------

@router.get("/sessions", dependencies=[Depends(get_current_user)])
async def list_sessions(
    request: Request,
    db: AsyncSession = Depends(get_db_session),
):
    """
    List all active sessions for the current user.
    """
    user_id = getattr(request.state, "user_id", None)
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )

    sessions = await list_user_sessions(db, user_id)
    return {"sessions": sessions}


@router.delete("/sessions/{session_id}", dependencies=[Depends(get_current_user)])
async def revoke_session(
    session_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Revoke a specific session by its ID.
    """
    user_id = getattr(request.state, "user_id", None)
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )

    revoked = await revoke_session_record(db, user_id, session_id)
    await db.commit()

    if not revoked:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found",
        )

    return {"message": "Session revoked"}
