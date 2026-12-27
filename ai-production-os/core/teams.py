"""
Team / Collaboration System for AI Production OS.

Organization management: create orgs, add/remove members, manage roles.
Project sharing: share projects with specific permission levels.

Roles: owner, admin, member, viewer
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import structlog
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger("teams")

# ---------------------------------------------------------------------------
# Valid roles and permissions
# ---------------------------------------------------------------------------

MAX_ORGS_PER_OWNER = 3

VALID_ROLES = {"owner", "admin", "member", "viewer"}

# Permission hierarchy: higher value = more permissions
ROLE_HIERARCHY: Dict[str, int] = {
    "owner": 4,
    "admin": 3,
    "member": 2,
    "viewer": 1,
}

# Project permission levels
PERMISSION_LEVELS = {"read", "write", "admin", "owner"}

# ---------------------------------------------------------------------------
# Organization management
# ---------------------------------------------------------------------------


async def create_org(
    session: AsyncSession,
    name: str,
    slug: str,
    owner_user_id: str,
    plan: str = "starter",
) -> str:
    """
    Create a new organization.

    Parameters
    ----------
    session : AsyncSession
    name : str
        Organization display name.
    slug : str
        URL-friendly unique identifier.
    owner_user_id : str
        UUID of the user who owns this org.
    plan : str
        Billing plan (starter, growth, pro, enterprise).

    Returns
    -------
    str
        The organization UUID.

    Raises
    ------
    ValueError
        If the slug is already taken, or the user owns too many organizations.
    """
    # Each organization gets its own monthly builds, so without a cap one
    # person could create organizations for unlimited builds
    await session.execute(
        text("SELECT 1 FROM users WHERE id = :uid FOR UPDATE"), {"uid": uuid.UUID(owner_user_id)}
    )
    owned = await session.execute(
        text("SELECT COUNT(*) FROM organizations WHERE owner_id = :uid"),
        {"uid": uuid.UUID(owner_user_id)},
    )
    if owned.scalar() >= MAX_ORGS_PER_OWNER:
        raise ValueError(f"You can own at most {MAX_ORGS_PER_OWNER} organizations")

    org_id = str(uuid.uuid4())

    try:
        await session.execute(
            text(
                "INSERT INTO organizations (id, name, slug, owner_id, plan) "
                "VALUES (:id, :name, :slug, :owner_id, :plan)"
            ),
            {
                "id": uuid.UUID(org_id),
                "name": name,
                "slug": slug,
                "owner_id": uuid.UUID(owner_user_id),
                "plan": plan,
            },
        )

        # Auto-add the owner as a member with 'owner' role
        await session.execute(
            text(
                "INSERT INTO org_members (org_id, user_id, role) "
                "VALUES (:org_id, :user_id, :role)"
            ),
            {
                "org_id": uuid.UUID(org_id),
                "user_id": uuid.UUID(owner_user_id),
                "role": "owner",
            },
        )

        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise ValueError(f"Slug '{slug}' is already taken")

    logger.info("org_created", org_id=org_id, name=name, slug=slug)
    return org_id


async def add_member(
    session: AsyncSession,
    org_id: str,
    user_id: str,
    role: str = "member",
    inviter_user_id: Optional[str] = None,
) -> str:
    """
    Add a member to an organization.

    Parameters
    ----------
    session : AsyncSession
    org_id : str
        Organization UUID.
    user_id : str
        User UUID to add.
    role : str
        Member role (owner, admin, member, viewer).
    inviter_user_id : str | None
        UUID of the user performing the invite (for audit).

    Returns
    -------
    str
        The membership record UUID.

    Raises
    ------
    ValueError
        If the role is invalid or user is already a member.
    """
    if role not in VALID_ROLES:
        raise ValueError(
            f"Invalid role '{role}'. Must be one of: {', '.join(sorted(VALID_ROLES))}"
        )

    membership_id = str(uuid.uuid4())

    try:
        await session.execute(
            text(
                "INSERT INTO org_members (id, org_id, user_id, role) "
                "VALUES (:id, :org_id, :user_id, :role)"
            ),
            {
                "id": uuid.UUID(membership_id),
                "org_id": uuid.UUID(org_id),
                "user_id": uuid.UUID(user_id),
                "role": role,
            },
        )

        # Log audit entry
        if inviter_user_id:
            await session.execute(
                text(
                    "INSERT INTO audit_logs (org_id, user_id, action, resource_type, resource_id, details) "
                    "VALUES (:org_id, :user_id, :action, :resource_type, :resource_id, :details)"
                ),
                {
                    "org_id": uuid.UUID(org_id),
                    "user_id": uuid.UUID(inviter_user_id),
                    "action": "member_added",
                    "resource_type": "org_member",
                    "resource_id": uuid.UUID(membership_id),
                    "details": '{"role": "' + role + '", "added_user_id": "' + user_id + '"}',
                },
            )

        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise ValueError(f"User '{user_id}' is already a member of this organization")

    logger.info(
        "member_added",
        org_id=org_id,
        user_id=user_id,
        role=role,
        membership_id=membership_id,
    )
    return membership_id


async def remove_member(
    session: AsyncSession,
    org_id: str,
    user_id: str,
    requester_user_id: Optional[str] = None,
) -> None:
    """
    Remove a member from an organization.

    Cannot remove the last owner.

    Parameters
    ----------
    session : AsyncSession
    org_id : str
        Organization UUID.
    user_id : str
        User UUID to remove.
    requester_user_id : str | None
        UUID of the user performing the removal (for audit).

    Raises
    ------
    ValueError
        If the user is the last owner, or not found.
    """
    # Check if user is an owner and whether they're the last one
    result = await session.execute(
        text(
            "SELECT role FROM org_members WHERE org_id = :org_id AND user_id = :user_id"
        ),
        {"org_id": uuid.UUID(org_id), "user_id": uuid.UUID(user_id)},
    )
    row = result.fetchone()
    if row is None:
        raise ValueError(f"User '{user_id}' is not a member of this organization")

    current_role = row[0]

    if current_role == "owner":
        # Count remaining owners
        owner_count = await session.execute(
            text(
                "SELECT COUNT(*) FROM org_members "
                "WHERE org_id = :org_id AND role = 'owner' AND user_id != :user_id"
            ),
            {"org_id": uuid.UUID(org_id), "user_id": uuid.UUID(user_id)},
        )
        if owner_count.scalar() == 0:
            raise ValueError("Cannot remove the last owner from the organization")

    await session.execute(
        text(
            "DELETE FROM org_members WHERE org_id = :org_id AND user_id = :user_id"
        ),
        {"org_id": uuid.UUID(org_id), "user_id": uuid.UUID(user_id)},
    )

    # Audit
    if requester_user_id:
        await session.execute(
            text(
                "INSERT INTO audit_logs (org_id, user_id, action, resource_type, details) "
                "VALUES (:org_id, :user_id, :action, :resource_type, :details)"
            ),
            {
                "org_id": uuid.UUID(org_id),
                "user_id": uuid.UUID(requester_user_id),
                "action": "member_removed",
                "resource_type": "org_member",
                "details": '{"removed_user_id": "' + user_id + '"}',
            },
        )

    await session.commit()
    logger.info("member_removed", org_id=org_id, user_id=user_id)


async def list_members(
    session: AsyncSession,
    org_id: str,
) -> List[Dict[str, Any]]:
    """
    List all members of an organization.

    Returns
    -------
    list[dict]
        ``[{"user_id": str, "email": str, "full_name": str, "role": str, "joined_at": str}, ...]``
    """
    result = await session.execute(
        text(
            "SELECT om.user_id, om.role, om.created_at, u.email, u.full_name "
            "FROM org_members om "
            "JOIN users u ON u.id = om.user_id "
            "WHERE om.org_id = :org_id "
            "ORDER BY om.created_at"
        ),
        {"org_id": uuid.UUID(org_id)},
    )

    rows = result.fetchall()
    return [
        {
            "user_id": str(row[0]),
            "role": row[1],
            "joined_at": str(row[2]),
            "email": row[3],
            "full_name": row[4],
        }
        for row in rows
    ]


async def update_role(
    session: AsyncSession,
    org_id: str,
    user_id: str,
    new_role: str,
    requester_user_id: Optional[str] = None,
) -> None:
    """
    Change a member's role within an organization.

    Parameters
    ----------
    session : AsyncSession
    org_id : str
    user_id : str
    new_role : str
        New role to assign.
    requester_user_id : str | None

    Raises
    ------
    ValueError
        If the role is invalid, user not a member, or user is the last owner.
    """
    if new_role not in VALID_ROLES:
        raise ValueError(
            f"Invalid role '{new_role}'. Must be one of: {', '.join(sorted(VALID_ROLES))}"
        )

    result = await session.execute(
        text(
            "SELECT role FROM org_members WHERE org_id = :org_id AND user_id = :user_id"
        ),
        {"org_id": uuid.UUID(org_id), "user_id": uuid.UUID(user_id)},
    )
    row = result.fetchone()
    if row is None:
        raise ValueError(f"User '{user_id}' is not a member of this organization")

    old_role = row[0]

    # Prevent demoting the last owner
    if old_role == "owner" and new_role != "owner":
        owner_count_result = await session.execute(
            text(
                "SELECT COUNT(*) FROM org_members "
                "WHERE org_id = :org_id AND role = 'owner' AND user_id != :user_id"
            ),
            {"org_id": uuid.UUID(org_id), "user_id": uuid.UUID(user_id)},
        )
        if owner_count_result.scalar() == 0:
            raise ValueError("Cannot demote the last owner from the organization")

    await session.execute(
        text(
            "UPDATE org_members SET role = :role WHERE org_id = :org_id AND user_id = :user_id"
        ),
        {"role": new_role, "org_id": uuid.UUID(org_id), "user_id": uuid.UUID(user_id)},
    )

    # Audit
    if requester_user_id:
        await session.execute(
            text(
                "INSERT INTO audit_logs (org_id, user_id, action, resource_type, details) "
                "VALUES (:org_id, :user_id, :action, :resource_type, :details)"
            ),
            {
                "org_id": uuid.UUID(org_id),
                "user_id": uuid.UUID(requester_user_id),
                "action": "role_updated",
                "resource_type": "org_member",
                "details": json.dumps({"user_id": user_id, "old_role": old_role, "new_role": new_role}),
            },
        )

    await session.commit()
    logger.info(
        "role_updated",
        org_id=org_id,
        user_id=user_id,
        old_role=old_role,
        new_role=new_role,
    )


# ---------------------------------------------------------------------------
# Project sharing
# ---------------------------------------------------------------------------

# We use a dedicated shared table for project access. Since the schema does not
# have a project_shares table, we store sharing info in the project graph JSONB.


async def share_project(
    session: AsyncSession,
    project_id: str,
    user_id: str,
    permission: str = "read",
) -> None:
    """
    Share a project with a user at a given permission level.

    Parameters
    ----------
    session : AsyncSession
    project_id : str
    user_id : str
    permission : str
        One of: ``"read"``, ``"write"``, ``"admin"``, ``"owner"``.

    Raises
    ------
    ValueError
        If the permission is invalid.
    """
    if permission not in PERMISSION_LEVELS:
        raise ValueError(
            f"Invalid permission '{permission}'. Must be one of: {', '.join(sorted(PERMISSION_LEVELS))}"
        )

    # Read current graph/meta, update shared_with
    result = await session.execute(
        text("SELECT graph FROM projects WHERE id = :pid"),
        {"pid": uuid.UUID(project_id)},
    )
    row = result.fetchone()
    if row is None:
        raise ValueError(f"Project '{project_id}' not found")

    graph = row[0] or {}
    shared_with = graph.get("shared_with", {})

    shared_with[user_id] = {
        "permission": permission,
        "shared_at": datetime.now(timezone.utc).isoformat(),
    }

    graph["shared_with"] = shared_with

    await session.execute(
        text("UPDATE projects SET graph = :graph WHERE id = :pid"),
        {"graph": json.dumps(graph), "pid": uuid.UUID(project_id)},
    )
    await session.commit()

    logger.info(
        "project_shared",
        project_id=project_id,
        user_id=user_id,
        permission=permission,
    )


async def unshare_project(
    session: AsyncSession,
    project_id: str,
    user_id: str,
) -> None:
    """
    Revoke a user's access to a project.

    Parameters
    ----------
    session : AsyncSession
    project_id : str
    user_id : str
    """
    result = await session.execute(
        text("SELECT graph FROM projects WHERE id = :pid"),
        {"pid": uuid.UUID(project_id)},
    )
    row = result.fetchone()
    if row is None:
        raise ValueError(f"Project '{project_id}' not found")

    graph = row[0] or {}
    shared_with = graph.get("shared_with", {})

    if user_id in shared_with:
        del shared_with[user_id]

    graph["shared_with"] = shared_with

    await session.execute(
        text("UPDATE projects SET graph = :graph WHERE id = :pid"),
        {"graph": json.dumps(graph), "pid": uuid.UUID(project_id)},
    )
    await session.commit()

    logger.info("project_unshared", project_id=project_id, user_id=user_id)


async def can_user_access(
    session: AsyncSession,
    user_id: str,
    project_id: str,
) -> Tuple[bool, Optional[str]]:
    """
    Check whether *user_id* can access *project_id*.

    Access is granted if:
    1. The user owns the project (projects.user_id), or
    2. The user is a member of the project's organization, or
    3. The project is explicitly shared with the user.

    Parameters
    ----------
    session : AsyncSession
    user_id : str
    project_id : str

    Returns
    -------
    tuple[bool, str | None]
        ``(access_granted, permission_level)``
    """
    # 1. Check ownership
    result = await session.execute(
        text(
            "SELECT org_id, user_id FROM projects WHERE id = :pid"
        ),
        {"pid": uuid.UUID(project_id)},
    )
    row = result.fetchone()
    if row is None:
        return (False, None)

    project_org_id, project_owner_id = row

    # Owner check
    if str(project_owner_id) == user_id:
        return (True, "owner")

    # 2. Check org membership
    member_result = await session.execute(
        text(
            "SELECT role FROM org_members WHERE org_id = :org_id AND user_id = :user_id"
        ),
        {"org_id": uuid.UUID(project_org_id), "user_id": uuid.UUID(user_id)},
    )
    member_row = member_result.fetchone()
    if member_row is not None:
        return (True, member_row[0])

    # 3. Check explicit sharing
    graph_result = await session.execute(
        text("SELECT graph FROM projects WHERE id = :pid"),
        {"pid": uuid.UUID(project_id)},
    )
    graph_row = graph_result.fetchone()
    if graph_row:
        graph = graph_row[0] or {}
        shared_with = graph.get("shared_with", {})
        if user_id in shared_with:
            return (True, shared_with[user_id].get("permission", "read"))

    return (False, None)


async def get_user_role_in_org(
    session: AsyncSession,
    org_id: str,
    user_id: str,
) -> Optional[str]:
    """
    Get a user's role within an organization.

    Returns the role string, or None if not a member.
    """
    result = await session.execute(
        text(
            "SELECT role FROM org_members WHERE org_id = :org_id AND user_id = :user_id"
        ),
        {"org_id": uuid.UUID(org_id), "user_id": uuid.UUID(user_id)},
    )
    row = result.fetchone()
    return row[0] if row else None
