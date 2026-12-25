"""
Audit Trail API for AI Production OS.

Provides REST endpoints for querying and managing audit logs.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from core.database import get_db_session
from core.audit import (
    get_audit_log,
    get_user_actions,
    get_resource_history,
    log_action,
)

router = APIRouter(prefix="/audit", tags=["audit-trail"])


class LogActionRequest(BaseModel):
    org_id: str = Field(..., max_length=256)
    user_id: str = Field(..., max_length=256)
    action: str = Field(..., max_length=64)
    resource_type: str = Field(..., max_length=64)
    resource_id: Optional[str] = Field(None, max_length=256)
    details: Optional[dict] = None


# ---------------------------------------------------------------------------
# GET /audit/logs - Query audit log
# ---------------------------------------------------------------------------

@router.get("/logs")
async def api_get_audit_log(
    org_id: Optional[str] = Query(None),
    user_id: Optional[str] = Query(None),
    action_type: Optional[str] = Query(None),
    resource_type: Optional[str] = Query(None),
    resource_id: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """Query audit logs with optional filters."""
    return await get_audit_log(
        session,
        org_id=org_id,
        user_id=user_id,
        action_type=action_type,
        resource_type=resource_type,
        resource_id=resource_id,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )


# ---------------------------------------------------------------------------
# GET /audit/users/{user_id}/actions
# ---------------------------------------------------------------------------

@router.get("/users/{user_id}/actions")
async def api_user_actions(
    user_id: str,
    limit: int = Query(50, ge=1, le=500),
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """Get all actions performed by a specific user."""
    actions = await get_user_actions(session, user_id, limit=limit)
    return {"user_id": user_id, "actions": actions}


# ---------------------------------------------------------------------------
# GET /audit/resources/{resource_type}/{resource_id}
# ---------------------------------------------------------------------------

@router.get("/resources/{resource_type}/{resource_id}")
async def api_resource_history(
    resource_type: str,
    resource_id: str,
    limit: int = Query(50, ge=1, le=500),
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """Get all changes made to a specific resource."""
    history = await get_resource_history(session, resource_type, resource_id, limit=limit)
    return {
        "resource_type": resource_type,
        "resource_id": resource_id,
        "history": history,
    }


# ---------------------------------------------------------------------------
# POST /audit/log - Manually log an action
# ---------------------------------------------------------------------------

@router.post("/log")
async def api_log_action(
    req: LogActionRequest,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """Manually record an audit log entry."""
    entry_id = await log_action(
        session,
        org_id=req.org_id,
        user_id=req.user_id,
        action=req.action,
        resource_type=req.resource_type,
        resource_id=req.resource_id,
        details=req.details,
    )
    return {"logged": True, "entry_id": entry_id}
