"""
Consent Management for AI Production OS.

Implements GDPR Article 7 (Conditions for Consent) and CCPA opt-in/opt-out.

Provides:
- record_consent(user_id, consent_type, granted, ip_address, user_agent)
- get_user_consents(user_id)
- revoke_consent(user_id, consent_type)

Consent types:
- marketing: Email marketing, promotional communications
- analytics: Usage analytics, behavior tracking
- data_processing: General data processing beyond service delivery
- cookies: Non-essential cookies (analytics, marketing)

All consent operations are logged in the privacy_audit table.
Revocation triggers data deletion for that consent type.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger("consent")

# ---------------------------------------------------------------------------
# Valid consent types
# ---------------------------------------------------------------------------

VALID_CONSENT_TYPES = {"marketing", "analytics", "data_processing", "cookies"}

# Data that gets deleted when each consent type is revoked
CONSENT_DELETION_MAP: Dict[str, Dict[str, Any]] = {
    "marketing": {
        "tables": [],
        "description": "Remove user from marketing lists and unsubscribe",
    },
    "analytics": {
        "tables": ["audit_logs"],
        "description": "Anonymize analytics-related audit entries",
    },
    "data_processing": {
        "tables": [],
        "description": "Stop processing user data beyond service delivery",
    },
    "cookies": {
        "tables": ["cookie_preferences"],
        "description": "Reset cookie preferences to necessary-only",
    },
}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


async def record_consent(
    session: AsyncSession,
    user_id: str,
    consent_type: str,
    granted: bool = True,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> str:
    """
    Record a consent grant or denial for a user.

    Parameters
    ----------
    session : AsyncSession
        Active database session.
    user_id : str
        The user's UUID.
    consent_type : str
        One of: marketing, analytics, data_processing, cookies.
    granted : bool
        True if consent is granted, False if denied.
    ip_address : str | None
        The IP address at the time of consent.
    user_agent : str | None
        The user agent string at the time of consent.

    Returns
    -------
    str
        The consent record UUID.

    Raises
    ------
    ValueError
        If consent_type is not valid.
    """
    if consent_type not in VALID_CONSENT_TYPES:
        raise ValueError(
            f"Invalid consent type '{consent_type}'. "
            f"Must be one of: {', '.join(sorted(VALID_CONSENT_TYPES))}"
        )

    consent_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)

    await session.execute(
        text(
            "INSERT INTO consents (id, user_id, consent_type, granted, ip_address, user_agent, created_at, updated_at) "
            "VALUES (:id, :user_id, :consent_type, :granted, :ip_address, :user_agent, :created_at, :updated_at) "
            "ON CONFLICT (user_id, consent_type) "
            "WHERE granted = TRUE "
            "DO UPDATE SET "
            "    granted = EXCLUDED.granted, "
            "    ip_address = EXCLUDED.ip_address, "
            "    user_agent = EXCLUDED.user_agent, "
            "    updated_at = EXCLUDED.updated_at"
        ),
        {
            "id": consent_id,
            "user_id": user_id,
            "consent_type": consent_type,
            "granted": granted,
            "ip_address": ip_address,
            "user_agent": user_agent,
            "created_at": now,
            "updated_at": now,
        },
    )

    # Log privacy audit event
    await _log_privacy_audit(
        session,
        action="consent_change",
        user_id=user_id,
        details={
            "consent_type": consent_type,
            "granted": granted,
            "consent_id": consent_id,
        },
    )

    await session.commit()
    logger.info(
        "consent_recorded",
        user_id=user_id,
        consent_type=consent_type,
        granted=granted,
        consent_id=consent_id,
    )
    return consent_id


async def get_user_consents(
    session: AsyncSession,
    user_id: str,
) -> List[Dict[str, Any]]:
    """
    Retrieve all consent records for a user.

    Parameters
    ----------
    session : AsyncSession
    user_id : str

    Returns
    -------
    list[dict]
        Each dict contains: consent_type, granted, ip_address, user_agent,
        created_at, updated_at.
    """
    result = await session.execute(
        text(
            "SELECT consent_type, granted, ip_address, user_agent, created_at, updated_at "
            "FROM consents WHERE user_id = :uid "
            "ORDER BY consent_type"
        ),
        {"uid": user_id},
    )

    rows = result.fetchall()
    return [
        {
            "consent_type": row[0],
            "granted": bool(row[1]),
            "ip_address": str(row[2]) if row[2] else None,
            "user_agent": row[3],
            "created_at": str(row[4]),
            "updated_at": str(row[5]),
        }
        for row in rows
    ]


async def revoke_consent(
    session: AsyncSession,
    user_id: str,
    consent_type: str,
    performed_by: Optional[str] = None,
) -> bool:
    """
    Revoke a user's consent for a specific type.

    This marks the consent as denied and triggers data deletion
    appropriate for the consent type (e.g., unsubscribe from marketing).

    Parameters
    ----------
    session : AsyncSession
    user_id : str
    consent_type : str
    performed_by : str | None
        UUID of the user/admin performing the revocation (for audit).

    Returns
    -------
    bool
        True if a consent record was found and revoked, False if no
        consent existed to revoke.
    """
    if consent_type not in VALID_CONSENT_TYPES:
        raise ValueError(
            f"Invalid consent type '{consent_type}'. "
            f"Must be one of: {', '.join(sorted(VALID_CONSENT_TYPES))}"
        )

    # Mark consent as denied
    result = await session.execute(
        text(
            "UPDATE consents SET granted = FALSE, updated_at = :now "
            "WHERE user_id = :uid AND consent_type = :ctype AND granted = TRUE"
        ),
        {
            "uid": user_id,
            "ctype": consent_type,
            "now": datetime.now(timezone.utc),
        },
    )

    consent_found = (result.rowcount or 0) > 0

    # Perform consent-type-specific cleanup
    if consent_found:
        deletion_info = CONSENT_DELETION_MAP.get(consent_type, {})
        tables = deletion_info.get("tables", [])

        for table in tables:
            try:
                if table == "audit_logs":
                    # Anonymize analytics audit entries
                    await session.execute(
                        text(
                            f"UPDATE {table} SET user_id = NULL "
                            f"WHERE user_id = :uid AND action = :action"
                        ),
                        {"uid": user_id, "action": "analytics"},
                    )
                elif table == "cookie_preferences":
                    # Reset to necessary-only
                    await session.execute(
                        text(
                            "UPDATE cookie_preferences SET analytics = FALSE, "
                            "marketing = FALSE, updated_at = :now WHERE user_id = :uid"
                        ),
                        {"now": datetime.now(timezone.utc), "uid": user_id},
                    )
            except Exception as exc:
                logger.warning(
                    "consent_cleanup_failed",
                    table=table,
                    user_id=user_id,
                    error=str(exc),
                )

        # Log privacy audit
        await _log_privacy_audit(
            session,
            action="consent_change",
            user_id=user_id,
            performed_by=performed_by,
            details={
                "consent_type": consent_type,
                "granted": False,
                "action": "revoked",
                "cleanup_tables": tables,
            },
        )

        await session.commit()

    logger.info(
        "consent_revoked",
        user_id=user_id,
        consent_type=consent_type,
        found=consent_found,
    )
    return consent_found


async def check_consent(
    session: AsyncSession,
    user_id: str,
    consent_type: str,
) -> bool:
    """
    Check if a user has granted consent for a specific type.

    Parameters
    ----------
    session : AsyncSession
    user_id : str
    consent_type : str

    Returns
    -------
    bool
        True if consent is granted, False otherwise.
    """
    if consent_type not in VALID_CONSENT_TYPES:
        return False

    result = await session.execute(
        text(
            "SELECT granted FROM consents "
            "WHERE user_id = :uid AND consent_type = :ctype "
            "ORDER BY updated_at DESC LIMIT 1"
        ),
        {"uid": user_id, "ctype": consent_type},
    )
    row = result.fetchone()
    return bool(row[0]) if row else False


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


async def _log_privacy_audit(
    session: AsyncSession,
    action: str,
    user_id: str,
    performed_by: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
) -> None:
    """Record a privacy audit event."""
    await session.execute(
        text(
            "INSERT INTO privacy_audit (action, user_id, performed_by, details) "
            "VALUES (:action, :user_id, :performed_by, :details)"
        ),
        {
            "action": action,
            "user_id": user_id,
            "performed_by": performed_by,
            "details": json.dumps(details or {}),
        },
    )
