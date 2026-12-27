"""
Audit Trail API v1 for AI Production OS.

Provides REST endpoints for querying and managing audit logs.

Routes:
- GET  /api/v1/audit/logs                  - query audit logs with filters
- GET  /api/v1/audit/users/{id}/actions    - get actions by a specific user
- GET  /api/v1/audit/resources/{type}/{id} - get history of a specific resource
- POST /api/v1/audit/log                   - manually record an audit entry
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from core.database import get_db_session
from core.rbac import verify_org_access, verify_project_access
from core.audit import (
    get_audit_log,
    get_user_actions,
    get_resource_history,
    log_action,
)

router = APIRouter(prefix="/audit", tags=["v1-audit"])


# ---------------------------------------------------------------------------
# Request/Response models
# ---------------------------------------------------------------------------


class LogActionRequest(BaseModel):
    """Request body for manually logging an audit entry."""

    org_id: str = Field(..., max_length=256, description="Organization UUID")
    action: str = Field(..., max_length=64, description="Action performed")
    resource_type: str = Field(..., max_length=64, description="Resource type")
    resource_id: Optional[str] = Field(None, max_length=256, description="Resource UUID")
    details: Optional[dict] = Field(None, description="Additional details")

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "org_id": "00000000-0000-0000-0000-000000000001",
                    "action": "project_created",
                    "resource_type": "project",
                    "resource_id": "00000000-0000-0000-0000-000000000003",
                    "details": {"name": "My Project"},
                }
            ]
        }
    }


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.get("/logs")
async def api_get_audit_log_v1(
    org_id: str = Query(..., description="Organization to read; needs its admin role"),
    user_id: Optional[str] = Query(None, description="Filter by user"),
    action_type: Optional[str] = Query(None, description="Filter by action type"),
    resource_type: Optional[str] = Query(None, description="Filter by resource type"),
    resource_id: Optional[str] = Query(None, description="Filter by resource ID"),
    date_from: Optional[str] = Query(None, description="Start date (ISO 8601)"),
    date_to: Optional[str] = Query(None, description="End date (ISO 8601)"),
    limit: int = Query(50, ge=1, le=500, description="Max results"),
    offset: int = Query(0, ge=0, description="Pagination offset"),
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """
    Query audit logs with optional filters.

    Supports filtering by organization, user, action type, resource,
    and date range. Results are paginated with `limit` and `offset`.
    """
    await verify_org_access(session, user["user_id"], org_id, minimum_role="admin")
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


@router.get("/users/{user_id}/actions")
async def api_user_actions_v1(
    user_id: str,
    limit: int = Query(50, ge=1, le=500, description="Max results"),
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """
    Get all actions performed by a specific user.

    Returns a list of audit log entries for the specified user,
    ordered by most recent first.
    """
    if user_id != user["user_id"]:
        raise HTTPException(status_code=403, detail="You can only read your own activity")
    actions = await get_user_actions(session, user_id, limit=limit)
    return {"user_id": user_id, "actions": actions}


@router.get("/resources/{resource_type}/{resource_id}")
async def api_resource_history_v1(
    resource_type: str,
    resource_id: str,
    limit: int = Query(50, ge=1, le=500, description="Max results"),
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """
    Get all changes made to a specific resource.

    Returns the full change history for a resource, including
    all modifications and the users who made them.
    """
    if resource_type != "project":
        raise HTTPException(status_code=400, detail="History is only available for projects")
    await verify_project_access(session, user["user_id"], resource_id, minimum_role="viewer")
    history = await get_resource_history(session, resource_type, resource_id, limit=limit)
    return {
        "resource_type": resource_type,
        "resource_id": resource_id,
        "history": history,
    }


@router.post("/log")
async def api_log_action_v1(
    req: LogActionRequest,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """
    Manually record an audit log entry.

    Useful for logging actions that originate outside the standard
    API flow or for backfilling audit data.
    """
    await verify_org_access(session, user["user_id"], req.org_id, minimum_role="admin")
    entry_id = await log_action(
        session,
        org_id=req.org_id,
        user_id=user["user_id"],  # never on someone else's behalf
        action=req.action,
        resource_type=req.resource_type,
        resource_id=req.resource_id,
        details=req.details,
    )
    return {"logged": True, "entry_id": entry_id}
