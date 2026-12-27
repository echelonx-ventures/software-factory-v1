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
    POST /auth/oauth/{provider_id}/start
    POST /auth/oauth/{provider_id}/finish
    POST /auth/email/send-code
    POST /auth/email/confirm
    GET  /auth/saml/metadata
    POST /auth/saml/acs
    POST /auth/mfa/setup
    POST /auth/mfa/enable
    POST /auth/mfa/disable
    GET  /auth/sessions
    DELETE /auth/sessions/{session_id}
"""

from __future__ import annotations

import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
import structlog
from pydantic import BaseModel, EmailStr, Field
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
from core import email_confirmation, mailer
from platform_config import signin
from core.auth_core import (
    hash_token,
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
from core.config_store import Provider, get_plan, load_providers, setting
from core.rbac import get_default_org_id, platform_admin_exists
from core.sessions import (
    create_session as create_session_record,
    list_user_sessions,
    revoke_session as revoke_session_record,
    revoke_all_sessions as revoke_all_sessions_record,
)

logger = structlog.get_logger("auth")

router = APIRouter(prefix="/auth", tags=["authentication"])

_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))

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


async def _start_session(
    db: AsyncSession, user: User, request: Request, org_id: Optional[str], mfa_verified: bool = False
) -> dict:
    """Sign the user in: create the tokens and session, and return the response body."""
    raw_refresh, record = create_refresh_token(str(user.id))
    record["device"] = _get_device_name(request)
    record["ip_address"] = _get_client_ip(request)
    record["user_agent"] = _get_user_agent(request)
    db.add(RefreshToken(**record))
    user.last_login_at = datetime.now(timezone.utc)
    await create_session_record(
        db,
        user_id=str(user.id),
        device=record["device"],
        ip_address=record["ip_address"],
        user_agent=record["user_agent"],
        token=raw_refresh,
    )
    return {
        "access_token": create_access_token(str(user.id), org_id=org_id, mfa_verified=mfa_verified),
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


async def _end_all_sessions(db: AsyncSession, user_id: str) -> None:
    from sqlalchemy import update

    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == uuid.UUID(user_id), RefreshToken.revoked.is_(False))
        .values(revoked=True, revoked_at=datetime.now(timezone.utc))
        .execution_options(synchronize_session=False)
    )
    await revoke_all_sessions_record(db, user_id)


async def _check_signup_allowed(db: AsyncSession) -> None:
    # Before setup is complete, the future admin still needs an account
    if not setting("signup_enabled") and await platform_admin_exists(db):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="New accounts are not being accepted at the moment",
        )


async def _create_workspace(
    db: AsyncSession, user: User, org_name: Optional[str] = None, org_slug: Optional[str] = None
) -> str:
    """Create the organization that will own the user's projects."""
    # Every user needs an organization: projects and quotas belong to one
    name = org_name or f"{user.full_name or user.email.split('@')[0]}'s workspace"
    slug = org_slug or (
        (re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "workspace")
        + "-" + secrets.token_hex(3)
    )
    org = Organization(name=name, slug=slug, plan=get_plan(None).code, owner_id=str(user.id))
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
    return org_id


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

@router.post("/register")
async def register(
    req: RegisterRequest,
    request: Request,
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Register a new user account.

    Also creates the organization (named ``org_name``, or a personal
    workspace) that will own the user's projects.
    """
    await _check_signup_allowed(db)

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

    org_id = await _create_workspace(db, user, req.org_name, req.org_slug)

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
    must_confirm = await email_confirmation.is_needed(db, str(user.id))
    if must_confirm:
        await email_confirmation.send_code(db, background, str(user.id))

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
            "must_confirm_email": must_confirm,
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
        # Take as long as a real check, so timing doesn't reveal who has an account
        verify_password(req.password, _DUMMY_HASH)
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
        await record_failed_login(db, str(user.id))
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    # With MFA the counter is only reset once the code is right; otherwise someone
    # who knows the password could reset it between batches of guesses
    if not user.mfa_enabled:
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

async def _use_recovery_code(db: AsyncSession, user_id: str, code: str) -> bool:
    """Spend a one-time recovery code. Returns False if it isn't valid."""
    result = await db.execute(
        text(
            "UPDATE mfa_recovery_codes SET used = TRUE "
            "WHERE user_id = :uid AND code_hash = :hash AND used = FALSE RETURNING id"
        ),
        {"uid": uuid.UUID(user_id), "hash": hash_recovery_code(code.upper())},
    )
    return result.first() is not None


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

    if await check_account_locked(db, user_id):
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail="Account is temporarily locked due to too many failed login attempts",
        )

    code = req.totp_code.replace(" ", "")
    if not verify_totp(user.mfa_secret, code) and not await _use_recovery_code(db, user_id, code):
        await record_failed_login(db, user_id)
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid MFA code",
        )
    await reset_failed_logins(db, user_id)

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

class ProfileUpdate(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=200)


@router.patch("/me")
async def update_me(
    req: ProfileUpdate,
    user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    """Change the signed-in user's name."""
    record = await db.get(User, uuid.UUID(user["user_id"]))
    if record is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    record.full_name = req.full_name.strip()
    await db.commit()
    return {"full_name": record.full_name}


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
        "is_platform_admin": record.role == "platform_admin",
        "must_confirm_email": await email_confirmation.is_needed(db, str(record.id)),
    }


# ---------------------------------------------------------------------------
# Email confirmation
# ---------------------------------------------------------------------------

class EmailCode(BaseModel):
    code: str = Field(..., max_length=20)


@router.post("/email/send-code")
async def send_email_code(
    background: BackgroundTasks,
    user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    """Email the signed-in user a new code."""
    await email_confirmation.send_code(db, background, user["user_id"])
    return {"ok": True}


@router.post("/email/confirm")
async def confirm_email(
    req: EmailCode,
    user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    """Confirm the signed-in user's address with the code from the email."""
    await email_confirmation.confirm(db, user["user_id"], req.code)
    return {"ok": True}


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
    from core.auth_core import hash_token

    # Look up refresh token by hash
    token_hash = hash_token(req.refresh_token)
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

RESET_LINK_LIFETIME = timedelta(hours=1)
RESET_EMAIL_INTERVAL = timedelta(minutes=2)


@router.post("/password/forgot")
async def forgot_password(
    req: PasswordForgotRequest,
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Email a single-use password reset link.

    Answers the same way whether or not the account exists.
    """
    if not await mailer.is_configured(db):
        logger.error("password_reset_unavailable", reason="no email provider or website address is set up")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Password reset is not available right now. Please contact support.",
        )

    now = datetime.now(timezone.utc)
    token = secrets.token_urlsafe(48)
    created = await db.execute(
        text(
            "INSERT INTO password_reset_tokens (user_id, token_hash, expires_at) "
            "SELECT u.id, :hash, :expires FROM users u "
            "WHERE u.email = :email AND u.status = 'active' AND NOT EXISTS ("
            "  SELECT 1 FROM password_reset_tokens t WHERE t.user_id = u.id AND t.created_at > :recent"
            ") RETURNING user_id"
        ),
        {
            "hash": hash_token(token),
            "expires": now + RESET_LINK_LIFETIME,
            "email": req.email.lower(),
            "recent": now - RESET_EMAIL_INTERVAL,
        },
    )
    if created.first() is not None:
        # In the background, so response time doesn't reveal that the account exists.
        # The token follows '#' to keep it out of server logs and Referer headers.
        background.add_task(
            mailer.send,
            req.email.lower(),
            f"Reset your {setting('site_name')} password",
            "Someone asked to reset the password for this account.\n\n"
            f"To choose a new password, open this link within an hour:\n"
            f"{setting('public_url')}/reset-password#{token}\n\n"
            "If it wasn't you, ignore this email; your password stays the same.\n",
        )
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
    Set a new password using the token from a reset email.

    Ends every session of the account. MFA, if enabled, stays enabled.
    """
    violations = validate_password_strength(req.new_password)
    if violations:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "Password does not meet policy", "violations": violations},
        )

    # Marking the token used and checking it are one step, so it works only once
    user_id = (
        await db.execute(
            text(
                "UPDATE password_reset_tokens SET used = TRUE "
                "WHERE token_hash = :hash AND used = FALSE AND expires_at > NOW() RETURNING user_id"
            ),
            {"hash": hash_token(req.token)},
        )
    ).scalar()
    user = await db.get(User, user_id) if user_id else None
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This reset link is invalid or has expired. Please request a new one.",
        )
    if not await check_password_history(db, str(user.id), req.new_password):
        # Rolls back, so the same link can be tried again with another password
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Cannot reuse a recent password",
        )

    now = datetime.now(timezone.utc)
    user.password_hash = hash_password(req.new_password)
    user.password_changed_at = now
    user.email_verified_at = user.email_verified_at or now
    await db.flush()
    await record_password_history(db, str(user.id), user.password_hash)
    await reset_failed_logins(db, str(user.id))
    await db.execute(
        text("UPDATE password_reset_tokens SET used = TRUE WHERE user_id = :uid"), {"uid": user.id}
    )
    await _end_all_sessions(db, str(user.id))
    await db.commit()

    return {"message": "Password changed. Please log in with your new password."}


# ---------------------------------------------------------------------------
# OAuth
# ---------------------------------------------------------------------------

class SignInStart(BaseModel):
    redirect_uri: str
    state: str
    verifier: str


class SignInFinish(BaseModel):
    code: str
    redirect_uri: str
    verifier: str


async def _signin_provider(db: AsyncSession, provider_id: str) -> Provider:
    for provider in await load_providers(db, "signin"):
        if provider.id == provider_id:
            return provider
    raise HTTPException(status_code=404, detail="This sign-in option is no longer available")


@router.post("/oauth/{provider_id}/start")
async def oauth_start(provider_id: str, req: SignInStart, db: AsyncSession = Depends(get_db_session)):
    """
    Get the address to send the visitor to.

    The website keeps ``state`` and ``verifier`` in the visitor's browser and
    checks ``state`` when they come back, so nobody can be signed in to someone
    else's account through a prepared link.
    """
    provider = await _signin_provider(db, provider_id)
    try:
        url = await signin.authorize_url(
            provider.type, provider.config, req.redirect_uri, req.state, req.verifier
        )
    except signin.SignInError as exc:
        logger.error("oauth_failed", provider=provider.name, error=str(exc))
        raise HTTPException(status_code=502, detail=f"{provider.name} is not available right now") from exc
    return {"url": url}


@router.post("/oauth/{provider_id}/finish")
async def oauth_finish(
    provider_id: str, req: SignInFinish, request: Request, db: AsyncSession = Depends(get_db_session)
):
    """Complete a sign-in with the code the provider sent back."""
    provider = await _signin_provider(db, provider_id)
    try:
        identity = await signin.fetch_identity(
            provider.type, provider.config, provider.secrets, req.code, req.redirect_uri, req.verifier
        )
    except signin.SignInError as exc:
        logger.error("oauth_failed", provider=provider.name, error=str(exc))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Sign-in with {provider.name} failed. Please try again.",
        ) from exc

    # The provider's user id identifies a returning user; emails can change hands
    account = (
        await db.execute(
            select(OAuthAccount).where(
                OAuthAccount.provider == provider.id,
                OAuthAccount.provider_user_id == identity["id"],
            )
        )
    ).scalar_one_or_none()

    if account:
        user = await db.get(User, account.user_id)
    else:
        user = await _link_oauth_account(db, provider.id, identity)

    if user.mfa_enabled:
        pending_token = create_pending_token(str(user.id))
        await db.commit()
        return {
            "mfa_required": True,
            "pending_token": pending_token,
            "message": "MFA verification required",
        }

    body = await _start_session(db, user, request, await get_default_org_id(db, str(user.id)))
    await db.commit()
    return body


async def _link_oauth_account(db: AsyncSession, provider: str, identity: dict) -> User:
    """Attach a first-time provider login to the user with its verified email."""
    email = (identity.get("email") or "").lower()
    if not email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Your account with this provider has no verified email address",
        )

    now = datetime.now(timezone.utc)
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is None:
        await _check_signup_allowed(db)
        user = User(
            email=email, full_name=identity.get("name"), password_changed_at=now, email_verified_at=now
        )
        db.add(user)
        await db.flush()
        await _create_workspace(db, user)
    elif user.email_verified_at is None:
        # Whoever registered this address never proved it was theirs. Lock them out,
        # or they would share the account with its real owner.
        user.password_hash = None
        user.mfa_enabled = False
        user.mfa_secret = None
        user.email_verified_at = now
        await _end_all_sessions(db, str(user.id))

    db.add(
        OAuthAccount(
            user_id=str(user.id),
            provider=provider,
            provider_user_id=identity["id"],
            provider_email=email,
        )
    )
    return user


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
async def saml_acs():
    """
    SAML Assertion Consumer Service (ACS). Not available yet.

    Before enabling it, the identity provider's certificate must come from the
    organization's own stored settings (never from the request), and an assertion
    may only sign in members of that organization.
    """
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="SAML sign-in is not available",
    )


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

    return {
        "secret": secret,
        "qr_code_url": qr_url,
        "message": "Verify a code to enable MFA. You will then get recovery codes.",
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
