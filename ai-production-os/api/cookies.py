"""
Cookie Consent Management for AI Production OS.

Cookie preferences API (CCPA/GDPR cookie consent):
- GET  /cookies/preferences    - get current cookie preferences
- POST /cookies/preferences    - set cookie preferences

Categories:
- necessary: Always enabled, cannot be disabled (session cookies, CSRF tokens)
- analytics: Usage analytics, behavior tracking cookies
- marketing: Marketing/advertising cookies

Non-necessary cookies are only set after explicit consent.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from core.database import get_db_session

logger = structlog.get_logger("cookies")

router = APIRouter(prefix="/cookies", tags=["cookies"])


# ---------------------------------------------------------------------------
# Request/Response models
# ---------------------------------------------------------------------------


class CookiePreferences(BaseModel):
    necessary: bool = True  # Always True, cannot be disabled
    analytics: bool = False
    marketing: bool = False


class CookiePreferencesResponse(BaseModel):
    necessary: bool
    analytics: bool
    marketing: bool
    updated_at: Optional[str] = None


# ---------------------------------------------------------------------------
# Banner configuration
# ---------------------------------------------------------------------------

COOKIE_CATEGORIES = {
    "necessary": {
        "name": "Necessary",
        "description": "Required for basic site functionality (sessions, security). Cannot be disabled.",
        "required": True,
    },
    "analytics": {
        "name": "Analytics",
        "description": "Help us understand how visitors interact with the platform.",
        "required": False,
    },
    "marketing": {
        "name": "Marketing",
        "description": "Used to deliver relevant advertisements and track ad performance.",
        "required": False,
    },
}


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.get("/preferences", response_model=CookiePreferencesResponse)
async def get_cookie_preferences(
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> CookiePreferencesResponse:
    """Get current cookie preferences for the authenticated user."""
    user_id = user["user_id"]

    result = await session.execute(
        text(
            "SELECT necessary, analytics, marketing, updated_at "
            "FROM cookie_preferences WHERE user_id = :uid"
        ),
        {"uid": user_id},
    )
    row = result.fetchone()

    if row is None:
        # Default: only necessary cookies enabled
        return CookiePreferencesResponse(
            necessary=True,
            analytics=False,
            marketing=False,
            updated_at=None,
        )

    return CookiePreferencesResponse(
        necessary=bool(row[0]),
        analytics=bool(row[1]),
        marketing=bool(row[2]),
        updated_at=str(row[3]) if row[3] else None,
    )


@router.post("/preferences", response_model=CookiePreferencesResponse)
async def set_cookie_preferences(
    preferences: CookiePreferences,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> CookiePreferencesResponse:
    """Set cookie preferences. Necessary cookies are always enabled."""
    user_id = user["user_id"]
    ip_address = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    now = datetime.now(timezone.utc)

    # Necessary cookies are always enabled
    necessary = True
    analytics = preferences.analytics
    marketing = preferences.marketing

    try:
        await session.execute(
            text(
                "INSERT INTO cookie_preferences "
                "(user_id, necessary, analytics, marketing, ip_address, user_agent, created_at, updated_at) "
                "VALUES (:uid, :necessary, :analytics, :marketing, :ip, :ua, :now, :now) "
                "ON CONFLICT (user_id) DO UPDATE SET "
                "    necessary = EXCLUDED.necessary, "
                "    analytics = EXCLUDED.analytics, "
                "    marketing = EXCLUDED.marketing, "
                "    ip_address = EXCLUDED.ip_address, "
                "    user_agent = EXCLUDED.user_agent, "
                "    updated_at = EXCLUDED.updated_at"
            ),
            {
                "uid": user_id,
                "necessary": necessary,
                "analytics": analytics,
                "marketing": marketing,
                "ip": ip_address,
                "ua": user_agent,
                "now": now,
            },
        )

        # Log privacy audit
        await session.execute(
            text(
                "INSERT INTO privacy_audit (action, user_id, performed_by, details) "
                "VALUES (:action, :user_id, :performed_by, :details)"
            ),
            {
                "action": "consent_change",
                "user_id": user_id,
                "performed_by": user_id,
                "details": json.dumps({
                    "consent_type": "cookies",
                    "analytics": analytics,
                    "marketing": marketing,
                }),
            },
        )

        await session.commit()
    except Exception as exc:
        await session.rollback()
        raise HTTPException(
            status_code=500, detail=f"Failed to save cookie preferences: {str(exc)}"
        )

    logger.info(
        "cookie_preferences_updated",
        user_id=user_id,
        analytics=analytics,
        marketing=marketing,
    )

    return CookiePreferencesResponse(
        necessary=necessary,
        analytics=analytics,
        marketing=marketing,
        updated_at=now.isoformat(),
    )


# ---------------------------------------------------------------------------
# Utility: Check if a cookie type is allowed for a user
# ---------------------------------------------------------------------------


async def can_set_cookie(
    session: AsyncSession,
    user_id: str,
    cookie_type: str,
) -> bool:
    """
    Check whether a specific cookie type can be set for a user.

    Parameters
    ----------
    session : AsyncSession
    user_id : str
    cookie_type : str
        One of: necessary, analytics, marketing.

    Returns
    -------
    bool
        True if the cookie can be set.
    """
    if cookie_type == "necessary":
        return True

    result = await session.execute(
        text(
            f"SELECT {cookie_type} FROM cookie_preferences WHERE user_id = :uid"
        ),
        {"uid": user_id},
    )
    row = result.fetchone()
    if row is None:
        return False

    return bool(row[0])
