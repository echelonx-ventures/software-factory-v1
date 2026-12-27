"""
Role-Based Access Control (RBAC) for AI Production OS.

Provides:
- ``require_role(role)`` -- FastAPI dependency for route-level RBAC
- ``can_create_project(user_id, org_id)`` -- quota + permission check
- ``can_delete_project(user_id, project_id)`` -- owner/admin only
- ``get_user_org_role(user_id, org_id)`` -- role lookup
"""

from __future__ import annotations

import uuid
from functools import wraps
from typing import Any, Callable, Optional

import structlog
from fastapi import Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from core.database import get_db_session
from core.billing import check_quota

logger = structlog.get_logger("rbac")

# ---------------------------------------------------------------------------
# Role hierarchy (must match teams.py)
# ---------------------------------------------------------------------------

ROLE_HIERARCHY: dict[str, int] = {
    "owner": 4,
    "admin": 3,
    "member": 2,
    "viewer": 1,
}


def _role_value(role: str) -> int:
    """Return the numeric hierarchy value for a role."""
    return ROLE_HIERARCHY.get(role.lower(), 0)


def _meets_minimum(current_role: str, required_role: str) -> bool:
    """Check if *current_role* meets or exceeds *required_role*."""
    return _role_value(current_role) >= _role_value(required_role)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


async def get_user_org_role(
    session: AsyncSession,
    org_id: str,
    user_id: str,
) -> Optional[str]:
    """
    Look up a user's role within an organization.

    Returns the role string, or ``None`` if the user is not a member.
    """
    result = await session.execute(
        text(
            "SELECT role FROM org_members WHERE org_id = :org_id AND user_id = :user_id"
        ),
        {"org_id": uuid.UUID(org_id), "user_id": uuid.UUID(user_id)},
    )
    row = result.fetchone()
    return row[0] if row else None


async def require_platform_admin(
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    """
    FastAPI dependency for operator-only routes.

    The role is granted directly in the database and read on every request:
    UPDATE users SET role = 'platform_admin' WHERE email = '...';
    """
    role = (
        await session.execute(
            text("SELECT role FROM users WHERE id = :uid AND status = 'active'"),
            {"uid": uuid.UUID(user["user_id"])},
        )
    ).scalar()
    if role != "platform_admin":
        raise HTTPException(status_code=403, detail="Access denied: platform admins only")
    return user


async def verify_can_manage_member(
    session: AsyncSession,
    user_id: str,
    org_id: str,
    *,
    target_user_id: Optional[str] = None,
    new_role: Optional[str] = None,
) -> None:
    """
    Check that a user may change an organization's membership.

    Needs the admin role, and nobody can grant a role above their own or
    change a member who outranks them. Raises HTTPException(403) otherwise.
    """
    role = await verify_org_access(session, user_id, org_id, minimum_role="admin")
    if new_role is not None and not _meets_minimum(role, new_role):
        raise HTTPException(status_code=403, detail="You cannot grant a role above your own")
    if target_user_id is not None:
        target_role = await get_user_org_role(session, org_id, target_user_id)
        if target_role is not None and not _meets_minimum(role, target_role):
            raise HTTPException(status_code=403, detail="You cannot change a member above your role")


async def get_default_org_id(session: AsyncSession, user_id: str) -> Optional[str]:
    """Return the organization the user joined first, or ``None``."""
    result = await session.execute(
        text(
            "SELECT org_id FROM org_members WHERE user_id = :uid "
            "ORDER BY created_at, id LIMIT 1"
        ),
        {"uid": uuid.UUID(user_id)},
    )
    org_id = result.scalar()
    return str(org_id) if org_id else None


async def can_create_project(
    session: AsyncSession,
    user_id: str,
    org_id: str,
) -> bool:
    """
    Check whether *user_id* can create a project in *org_id*.

    Requirements:
    1. User is a member of the organization (role != None).
    2. Organization is not over its build quota (unless enterprise).

    Returns
    -------
    bool
    """
    # Check membership
    role = await get_user_org_role(session, org_id, user_id)
    if role is None:
        return False

    # Viewers cannot create projects
    if not _meets_minimum(role, "member"):
        return False

    # Check build quota
    quota = await check_quota(session, org_id, resource="builds")
    if not quota["allowed"]:
        return False

    return True


async def can_delete_project(
    session: AsyncSession,
    user_id: str,
    project_id: str,
) -> bool:
    """
    Check whether *user_id* can delete *project_id*.

    Only the project owner or org admins/owners can delete.

    Returns
    -------
    bool
    """
    # Find the project and its org
    result = await session.execute(
        text("SELECT org_id, user_id FROM projects WHERE id = :pid"),
        {"pid": uuid.UUID(project_id)},
    )
    row = result.fetchone()
    if row is None:
        return False

    project_org_id, project_owner_id = row

    # Project owner can always delete
    if str(project_owner_id) == user_id:
        return True

    # Check org role (admin or owner only)
    role = await get_user_org_role(session, str(project_org_id), user_id)
    if role is None:
        return False

    return _meets_minimum(role, "admin")


async def can_edit_project(
    session: AsyncSession,
    user_id: str,
    project_id: str,
) -> bool:
    """
    Check whether *user_id* can edit *project_id*.

    The project owner or org members (and above) can edit.
    """
    result = await session.execute(
        text("SELECT org_id, user_id FROM projects WHERE id = :pid"),
        {"pid": uuid.UUID(project_id)},
    )
    row = result.fetchone()
    if row is None:
        return False

    project_org_id, project_owner_id = row

    if str(project_owner_id) == user_id:
        return True

    role = await get_user_org_role(session, str(project_org_id), user_id)
    if role is None:
        return False

    # Members and above can edit
    return _meets_minimum(role, "member")


# ---------------------------------------------------------------------------
# FastAPI dependency: require_role
# ---------------------------------------------------------------------------


def require_role(
    required_role: str,
    org_id_param: str = "org_id",
) -> Callable:
    """
    FastAPI dependency factory that enforces a minimum role on a route.

    The org_id is extracted from the request path/query params.

    Usage:
        @router.get("/orgs/{org_id}/settings")
        async def settings(
            org_id: str,
            user: dict = Depends(get_current_user),
            _role: None = Depends(require_role("admin")),
        ):
            ...

    Parameters
    ----------
    required_role : str
        Minimum role required (owner, admin, member, viewer).
    org_id_param : str
        The name of the path/query parameter that contains the org_id.

    Returns
    -------
    Callable
        A FastAPI dependency coroutine.

    Raises
    ------
    HTTPException(403)
        If the user does not have the required role.
    """
    from fastapi import Request

    async def _dependency(
        request: Request,
        user: dict = Depends(__import__("auth", fromlist=["get_current_user"]).get_current_user),
        session: AsyncSession = Depends(get_db_session),
    ) -> dict:
        user_id = user.get("user_id")
        org_id = request.path_params.get(org_id_param) or request.query_params.get(org_id_param)

        if org_id is None:
            raise HTTPException(
                status_code=400,
                detail=f"Missing required parameter: {org_id_param}",
            )

        role = await get_user_org_role(session, org_id, user_id)
        if role is None:
            raise HTTPException(
                status_code=403,
                detail="You are not a member of this organization",
            )

        if not _meets_minimum(role, required_role):
            raise HTTPException(
                status_code=403,
                detail=f"Required role: {required_role} or higher. Your role: {role}",
            )

        # Attach role info to request state for downstream use
        request.state.user = user
        request.state.org_id = org_id
        request.state.user_role = role

        return {
            "user_id": user_id,
            "org_id": org_id,
            "role": role,
        }

    return _dependency


# ---------------------------------------------------------------------------
# Simpler inline role checker (for use within route handlers)
# ---------------------------------------------------------------------------


async def verify_org_access(
    session: AsyncSession,
    user_id: str,
    org_id: str,
    minimum_role: str = "member",
) -> str:
    """
    Verify user has at least *minimum_role* in the org.

    Returns the user's role string.

    Raises HTTPException(403) on failure.
    """
    role = await get_user_org_role(session, org_id, user_id)
    if role is None:
        raise HTTPException(
            status_code=403,
            detail="Access denied: not an organization member",
        )
    if not _meets_minimum(role, minimum_role):
        raise HTTPException(
            status_code=403,
            detail=f"Access denied: requires {minimum_role} role or higher",
        )
    return role


async def verify_project_access(
    session: AsyncSession,
    user_id: str,
    project_id: str,
    minimum_role: str = "member",
) -> str:
    """
    Verify user has access to a project and returns their role.

    Returns the role string.

    Raises HTTPException(403 or 404) on failure.
    """
    result = await session.execute(
        text("SELECT org_id, user_id FROM projects WHERE id = :pid"),
        {"pid": uuid.UUID(project_id)},
    )
    row = result.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Project not found")

    project_org_id, project_owner_id = row

    # Project owner bypasses org role checks
    if str(project_owner_id) == user_id:
        return "owner"

    role = await get_user_org_role(session, str(project_org_id), user_id)
    if role is None:
        raise HTTPException(
            status_code=403,
            detail="Access denied: not an organization member",
        )
    if not _meets_minimum(role, minimum_role):
        raise HTTPException(
            status_code=403,
            detail=f"Access denied: requires {minimum_role} role or higher",
        )
    return role
