"""
Teams API v1 for AI Production OS.

Organization and team management: create orgs, manage members,
assign roles, and share projects.

Routes:
- POST /api/v1/teams/orgs          - create an organization
- GET  /api/v1/teams/orgs/{id}/members - list org members
- POST /api/v1/teams/orgs/{id}/members - add a member
- DELETE /api/v1/teams/orgs/{id}/members/{uid} - remove a member
- PATCH /api/v1/teams/orgs/{id}/members/{uid} - update member role
- POST /api/v1/teams/projects/{id}/share - share a project
- DELETE /api/v1/teams/projects/{id}/share/{uid} - revoke project access
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from core.database import get_db_session
from core.rbac import verify_can_manage_member, verify_org_access, verify_project_access
from core.teams import (
    create_org,
    add_member,
    remove_member,
    list_members,
    update_role,
    share_project,
    unshare_project,
    VALID_ROLES,
    PERMISSION_LEVELS,
)

router = APIRouter(prefix="/teams", tags=["v1-teams"])


# ---------------------------------------------------------------------------
# Request/Response models
# ---------------------------------------------------------------------------


class CreateOrgRequest(BaseModel):
    """Request body for creating an organization."""

    name: str = Field(..., min_length=1, max_length=256, description="Organization name")
    slug: str = Field(..., min_length=1, max_length=128, description="URL-friendly slug")

    model_config = {
        "json_schema_extra": {
            "examples": [
                {"name": "Acme Corp", "slug": "acme-corp"}
            ]
        }
    }


class AddMemberRequest(BaseModel):
    """Request body for adding an org member."""

    user_id: str = Field(..., description="User UUID to add")
    role: str = Field("member", description="Member role: owner, admin, member, viewer")

    model_config = {
        "json_schema_extra": {
            "examples": [
                {"user_id": "00000000-0000-0000-0000-000000000002", "role": "member"}
            ]
        }
    }


class UpdateRoleRequest(BaseModel):
    """Request body for updating a member's role."""

    role: str = Field(..., description="New role: owner, admin, member, viewer")


class ShareProjectRequest(BaseModel):
    """Request body for sharing a project."""

    user_id: str = Field(..., description="User UUID to share with")
    permission: str = Field("read", description="Permission: read, write, admin, owner")


class MemberEntry(BaseModel):
    """Organization member entry."""

    user_id: str
    role: str
    joined_at: str
    email: Optional[str] = None
    full_name: Optional[str] = None


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.post("/orgs")
async def create_org_v1(
    req: CreateOrgRequest,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """
    Create a new organization.

    The creating user is automatically added as an 'owner'.
    The slug must be unique across all organizations.
    """
    try:
        org_id = await create_org(
            session,
            name=req.name,
            slug=req.slug,
            owner_user_id=user["user_id"],
        )
        return {
            "ok": True,
            "org_id": org_id,
            "name": req.name,
            "slug": req.slug,
            "plan": "starter",
        }
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.get("/orgs/{org_id}/members", response_model=List[MemberEntry])
async def list_org_members_v1(
    org_id: str,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> List[MemberEntry]:
    """
    List all members of an organization.

    Returns user details, roles, and join dates for all org members.
    """
    await verify_org_access(session, user["user_id"], org_id, minimum_role="viewer")
    try:
        members = await list_members(session, org_id)
        return [
            MemberEntry(
                user_id=m["user_id"],
                role=m["role"],
                joined_at=m["joined_at"],
                email=m.get("email"),
                full_name=m.get("full_name"),
            )
            for m in members
        ]
    except Exception as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/orgs/{org_id}/members")
async def add_org_member_v1(
    org_id: str,
    req: AddMemberRequest,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """
    Add a member to the organization.

    The inviter must have admin or owner role. The new member
    receives the specified role (default: member).
    """
    if req.role not in VALID_ROLES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid role '{req.role}'. Must be one of: {', '.join(sorted(VALID_ROLES))}",
        )
    await verify_can_manage_member(session, user["user_id"], org_id, new_role=req.role)
    try:
        membership_id = await add_member(
            session,
            org_id=org_id,
            user_id=req.user_id,
            role=req.role,
            inviter_user_id=user["user_id"],
        )
        return {"ok": True, "membership_id": membership_id}
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.delete("/orgs/{org_id}/members/{user_id}")
async def remove_org_member_v1(
    org_id: str,
    user_id: str,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """
    Remove a member from the organization.

    Cannot remove the last owner. The requester must have admin
    or owner role.
    """
    if user_id != user["user_id"]:  # anyone may leave
        await verify_can_manage_member(session, user["user_id"], org_id, target_user_id=user_id)
    try:
        await remove_member(
            session,
            org_id=org_id,
            user_id=user_id,
            requester_user_id=user["user_id"],
        )
        return {"ok": True, "message": f"Member {user_id} removed"}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.patch("/orgs/{org_id}/members/{user_id}")
async def update_member_role_v1(
    org_id: str,
    user_id: str,
    req: UpdateRoleRequest,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """
    Update a member's role within the organization.

    The requester must have admin or owner role.
    Cannot demote the last owner.
    """
    if req.role not in VALID_ROLES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid role '{req.role}'. Must be one of: {', '.join(sorted(VALID_ROLES))}",
        )
    await verify_can_manage_member(
        session, user["user_id"], org_id, target_user_id=user_id, new_role=req.role
    )
    try:
        await update_role(
            session,
            org_id=org_id,
            user_id=user_id,
            new_role=req.role,
            requester_user_id=user["user_id"],
        )
        return {"ok": True, "message": f"Role updated to {req.role}"}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/projects/{project_id}/share")
async def share_project_v1(
    project_id: str,
    req: ShareProjectRequest,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """
    Share a project with a specific user.

    Grants the specified permission level (read, write, admin, owner)
    to the target user for this project.
    """
    if req.permission not in PERMISSION_LEVELS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid permission '{req.permission}'. Must be one of: {', '.join(sorted(PERMISSION_LEVELS))}",
        )
    await verify_project_access(session, user["user_id"], project_id, minimum_role="admin")
    try:
        await share_project(
            session,
            project_id=project_id,
            user_id=req.user_id,
            permission=req.permission,
        )
        return {"ok": True, "message": f"Project shared with {req.user_id}"}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.delete("/projects/{project_id}/share/{user_id}")
async def unshare_project_v1(
    project_id: str,
    user_id: str,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """
    Revoke a user's access to a project.

    Removes the shared access permissions for the specified user.
    """
    await verify_project_access(session, user["user_id"], project_id, minimum_role="admin")
    try:
        await unshare_project(
            session,
            project_id=project_id,
            user_id=user_id,
        )
        return {"ok": True, "message": f"Access revoked for {user_id}"}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
