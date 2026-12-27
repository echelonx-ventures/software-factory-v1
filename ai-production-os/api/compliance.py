"""
Compliance API Endpoints for AI Production OS.

Implements GDPR/CCPA compliance endpoints:
- POST   /compliance/export-data           - initiate data export
- GET    /compliance/export-data/{id}      - get export status/download
- POST   /compliance/delete-account        - initiate right to be forgotten
- GET    /compliance/deletion/{id}         - get deletion status
- GET    /compliance/consents              - view my consents
- POST   /compliance/consents/{type}       - update consent
- GET    /compliance/privacy-data          - get what data we store about me

All operations are logged in the privacy_audit table.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from core.consent import (
    VALID_CONSENT_TYPES,
    check_consent,
    get_user_consents,
    record_consent,
    revoke_consent,
)
from core.data_deletion import (
    cancel_deletion,
    execute_right_to_be_forgotten,
    get_deletion_status,
    schedule_deletion,
)
from core.data_export import (
    export_data_request,
    export_user_data,
    get_export_file_content,
)
from core.database import get_db_session

logger = structlog.get_logger("compliance_api")

router = APIRouter(prefix="/compliance", tags=["compliance"])


# ---------------------------------------------------------------------------
# Request/Response models
# ---------------------------------------------------------------------------


class ExportRequest(BaseModel):
    format: str = "json"  # json or zip


class DeleteAccountRequest(BaseModel):
    reason: Optional[str] = None
    delay_days: int = 30  # Grace period


class ConsentUpdateRequest(BaseModel):
    granted: bool = True
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None


class PrivacyDataResponse(BaseModel):
    user_id: str
    data_categories: Dict[str, Any]


# ---------------------------------------------------------------------------
# Export Data
# ---------------------------------------------------------------------------


@router.post("/export-data")
async def initiate_data_export(
    payload: ExportRequest,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> Dict[str, Any]:
    """Initiate a data export (GDPR Article 20 - Data Portability)."""
    user_id = user["user_id"]

    try:
        export_id = await export_user_data(
            session,
            user_id=user_id,
            format=payload.format,
            requested_by=user_id,
        )
        return {
            "ok": True,
            "export_id": export_id,
            "format": payload.format,
            "message": "Data export completed. File available for 7 days.",
        }
    except Exception as exc:
        logger.error("export_failed", user_id=user_id, error=str(exc))
        raise HTTPException(
            status_code=500, detail=f"Export failed: {str(exc)}"
        )


@router.get("/export-data/{export_id}")
async def get_export_status(
    export_id: str,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> Dict[str, Any]:
    """Get the status of a data export request."""
    result = await export_data_request(session, export_id)
    if result is None or result["user_id"] != user["user_id"]:
        raise HTTPException(
            status_code=404, detail="Export not found or expired"
        )
    return result


# ---------------------------------------------------------------------------
# Delete Account (Right to be Forgotten)
# ---------------------------------------------------------------------------


@router.post("/delete-account")
async def initiate_account_deletion(
    payload: DeleteAccountRequest,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> Dict[str, Any]:
    """
    Initiate account deletion (GDPR Article 17 - Right to be Forgotten).

    By default, deletion is scheduled after a 30-day grace period.
    During the grace period, the deletion can be cancelled.
    """
    user_id = user["user_id"]

    try:
        request_id = await schedule_deletion(
            session,
            user_id=user_id,
            delay_days=payload.delay_days,
            requested_by=user_id,
            reason=payload.reason,
        )
        return {
            "ok": True,
            "request_id": request_id,
            "status": "scheduled",
            "grace_period_days": payload.delay_days,
            "message": (
                f"Account deletion scheduled. "
                f"Your data will be deleted in {payload.delay_days} days. "
                f"Request ID: {request_id}"
            ),
        }
    except Exception as exc:
        logger.error("deletion_schedule_failed", user_id=user_id, error=str(exc))
        raise HTTPException(
            status_code=500, detail=f"Deletion scheduling failed: {str(exc)}"
        )


@router.get("/deletion/{request_id}")
async def get_deletion_request_status(
    request_id: str,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> Dict[str, Any]:
    """Get the status of a deletion request."""
    result = await get_deletion_status(session, request_id)
    if result is None or result["user_id"] != user["user_id"]:
        raise HTTPException(
            status_code=404, detail="Deletion request not found"
        )
    return result


@router.post("/deletion/{request_id}/cancel")
async def cancel_deletion_request(
    request_id: str,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> Dict[str, Any]:
    """Cancel a pending deletion request."""
    request = await get_deletion_status(session, request_id)
    if request is None or request["user_id"] != user["user_id"]:
        raise HTTPException(status_code=404, detail="Deletion request not found")
    cancelled = await cancel_deletion(session, request_id)
    if not cancelled:
        raise HTTPException(
            status_code=404,
            detail="Deletion request not found or cannot be cancelled (already processed)",
        )
    return {"ok": True, "message": "Deletion request cancelled"}


# ---------------------------------------------------------------------------
# Consent Management
# ---------------------------------------------------------------------------


@router.get("/consents")
async def list_my_consents(
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> Dict[str, Any]:
    """View all my consent records (GDPR Article 7)."""
    user_id = user["user_id"]
    consents = await get_user_consents(session, user_id)
    return {
        "user_id": user_id,
        "consents": consents,
        "valid_types": sorted(VALID_CONSENT_TYPES),
    }


@router.post("/consents/{consent_type}")
async def update_consent(
    consent_type: str,
    payload: ConsentUpdateRequest,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> Dict[str, Any]:
    """Grant or revoke a specific consent."""
    user_id = user["user_id"]

    if consent_type not in VALID_CONSENT_TYPES:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Invalid consent type '{consent_type}'. "
                f"Must be one of: {', '.join(sorted(VALID_CONSENT_TYPES))}"
            ),
        )

    try:
        if payload.granted:
            consent_id = await record_consent(
                session,
                user_id=user_id,
                consent_type=consent_type,
                granted=True,
                ip_address=payload.ip_address,
                user_agent=payload.user_agent,
            )
            return {
                "ok": True,
                "consent_type": consent_type,
                "granted": True,
                "consent_id": consent_id,
            }
        else:
            revoked = await revoke_consent(
                session,
                user_id=user_id,
                consent_type=consent_type,
                performed_by=user_id,
            )
            return {
                "ok": True,
                "consent_type": consent_type,
                "granted": False,
                "revoked": revoked,
            }
    except Exception as exc:
        logger.error(
            "consent_update_failed",
            user_id=user_id,
            consent_type=consent_type,
            error=str(exc),
        )
        raise HTTPException(
            status_code=500, detail=f"Consent update failed: {str(exc)}"
        )


# ---------------------------------------------------------------------------
# Privacy Data (Transparency)
# ---------------------------------------------------------------------------


@router.get("/privacy-data")
async def get_privacy_data(
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> Dict[str, Any]:
    """
    Get a summary of what personal data we store about the user.

    This is the 'right to be informed' under GDPR Article 13/14.
    """
    user_id = user["user_id"]

    from sqlalchemy import text as sql_text

    data_categories: Dict[str, Any] = {}

    # User profile
    result = await session.execute(
        sql_text(
            "SELECT email, full_name, role, status, mfa_enabled, "
            "last_login_at, created_at "
            "FROM users WHERE id = :uid"
        ),
        {"uid": user_id},
    )
    user_row = result.fetchone()
    if user_row:
        data_categories["profile"] = {
            "fields": [
                "email", "full_name", "role", "status",
                "mfa_enabled", "last_login_at", "created_at",
            ],
            "retention": "Until account deletion",
        }

    # Projects
    result = await session.execute(
        sql_text(
            "SELECT COUNT(*), MIN(created_at), MAX(created_at) "
            "FROM projects WHERE user_id = :uid"
        ),
        {"uid": user_id},
    )
    proj_row = result.fetchone()
    data_categories["projects"] = {
        "count": proj_row[0] if proj_row else 0,
        "fields": ["name", "prompt", "graph", "stack", "status"],
        "retention": "Until account deletion or project deletion",
    }

    # Billing
    result = await session.execute(
        sql_text(
            "SELECT COUNT(*), COALESCE(SUM(be.amount), 0) "
            "FROM billing_events be "
            "JOIN org_members om ON om.org_id = be.org_id "
            "WHERE om.user_id = :uid"
        ),
        {"uid": user_id},
    )
    bill_row = result.fetchone()
    data_categories["billing"] = {
        "record_count": bill_row[0] if bill_row else 0,
        "total_amount": float(bill_row[1]) if bill_row else 0.0,
        "fields": ["amount", "currency", "event_type", "created_at"],
        "retention": "7 years (legal requirement)",
    }

    # Audit logs
    result = await session.execute(
        sql_text(
            "SELECT COUNT(*) FROM audit_logs WHERE user_id = :uid"
        ),
        {"uid": user_id},
    )
    audit_row = result.fetchone()
    data_categories["audit_logs"] = {
        "record_count": audit_row[0] if audit_row else 0,
        "fields": ["action", "resource_type", "resource_id", "details"],
        "retention": "7 years",
    }

    # Consents
    consents = await get_user_consents(session, user_id)
    data_categories["consents"] = {
        "records": consents,
        "retention": "As long as consent is active",
    }

    # Organization memberships
    result = await session.execute(
        sql_text(
            "SELECT COUNT(*) FROM org_members WHERE user_id = :uid"
        ),
        {"uid": user_id},
    )
    org_row = result.fetchone()
    data_categories["organizations"] = {
        "membership_count": org_row[0] if org_row else 0,
        "fields": ["role", "joined_at"],
        "retention": "While member of the organization",
    }

    # Sessions
    result = await session.execute(
        sql_text(
            "SELECT COUNT(*) FROM sessions WHERE user_id = :uid"
        ),
        {"uid": user_id},
    )
    session_row = result.fetchone()
    data_categories["sessions"] = {
        "active_sessions": session_row[0] if session_row else 0,
        "fields": ["token", "expires_at", "created_at"],
        "retention": "30 days after last activity",
    }

    return {
        "user_id": user_id,
        "data_categories": data_categories,
        "your_rights": [
            "Right to access (Article 15)",
            "Right to rectification (Article 16)",
            "Right to erasure / Right to be forgotten (Article 17)",
            "Right to data portability (Article 20)",
            "Right to object (Article 21)",
            "Right to withdraw consent (Article 7(3))",
        ],
    }
