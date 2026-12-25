"""
Unit tests for core.teams module.

Tests org creation, member management, role validation,
cascade restrictions (cannot remove last owner), and project sharing.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import text


# ---------------------------------------------------------------------------
# create_org tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_org_with_auto_owner(async_session: Any, test_user_id: str) -> None:
    """create_org should create an org and auto-add the user as an owner."""
    from ai_production_os.core.teams import create_org

    org_id = await create_org(async_session, "Auto Owner Org", "auto-owner", test_user_id)
    assert org_id is not None

    # Verify the owner was auto-added
    result = await async_session.execute(
        text("SELECT role FROM org_members WHERE org_id = :org_id AND user_id = :user_id"),
        {"org_id": org_id, "user_id": test_user_id},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] == "owner"


@pytest.mark.asyncio
async def test_create_org_duplicate_slug(async_session: Any, test_user_id: str) -> None:
    """Creating org with duplicate slug should raise ValueError."""
    from ai_production_os.core.teams import create_org

    await create_org(async_session, "Dup Org", "dup-slug", test_user_id)

    with pytest.raises(ValueError, match="already taken"):
        await create_org(async_session, "Dup Org 2", "dup-slug", test_user_id)


@pytest.mark.asyncio
async def test_create_org_custom_plan(async_session: Any, test_user_id: str) -> None:
    """create_org should accept custom plan."""
    from ai_production_os.core.teams import create_org

    org_id = await create_org(async_session, "Pro Org", "pro-org", test_user_id, plan="pro")

    result = await async_session.execute(
        text("SELECT plan FROM organizations WHERE id = :id"),
        {"id": org_id},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] == "pro"


# ---------------------------------------------------------------------------
# add_member tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_add_member_valid_role(async_session: Any, seeded_org: str, test_user_id: str) -> None:
    """add_member should add a member with a valid role."""
    from ai_production_os.core.teams import add_member

    new_user_id = str(__import__("uuid").uuid4())
    # Create a user first (no org membership yet)
    await async_session.execute(
        text("INSERT INTO users (id, email, role, status) VALUES (:id, :email, 'founder', 'active')"),
        {"id": new_user_id, "email": "new@example.com"},
    )
    await async_session.commit()

    membership_id = await add_member(async_session, seeded_org, new_user_id, role="member")
    assert membership_id is not None

    result = await async_session.execute(
        text("SELECT role FROM org_members WHERE user_id = :uid AND org_id = :oid"),
        {"uid": new_user_id, "oid": seeded_org},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] == "member"


@pytest.mark.asyncio
async def test_add_member_invalid_role(async_session: Any, seeded_org: str) -> None:
    """add_member should reject invalid roles."""
    from ai_production_os.core.teams import add_member

    new_user_id = str(__import__("uuid").uuid4())
    await async_session.execute(
        text("INSERT INTO users (id, email, role, status) VALUES (:id, :email, 'founder', 'active')"),
        {"id": new_user_id, "email": "invalid-role@example.com"},
    )
    await async_session.commit()

    with pytest.raises(ValueError, match="Invalid role"):
        await add_member(async_session, seeded_org, new_user_id, role="superadmin")


@pytest.mark.asyncio
async def test_add_member_duplicate(async_session: Any, seeded_org: str, test_user_id: str) -> None:
    """add_member should reject duplicate membership."""
    from ai_production_os.core.teams import add_member

    # test_user_id is already an owner of seeded_org
    with pytest.raises(ValueError, match="already a member"):
        await add_member(async_session, seeded_org, test_user_id, role="member")


@pytest.mark.asyncio
async def test_add_member_admin_role(async_session: Any, seeded_org: str) -> None:
    """add_member should accept admin role."""
    from ai_production_os.core.teams import add_member

    new_user_id = str(__import__("uuid").uuid4())
    await async_session.execute(
        text("INSERT INTO users (id, email, role, status) VALUES (:id, :email, 'founder', 'active')"),
        {"id": new_user_id, "email": "admin-user@example.com"},
    )
    await async_session.commit()

    membership_id = await add_member(async_session, seeded_org, new_user_id, role="admin")
    assert membership_id is not None


@pytest.mark.asyncio
async def test_add_member_viewer_role(async_session: Any, seeded_org: str) -> None:
    """add_member should accept viewer role."""
    from ai_production_os.core.teams import add_member

    new_user_id = str(__import__("uuid").uuid4())
    await async_session.execute(
        text("INSERT INTO users (id, email, role, status) VALUES (:id, :email, 'founder', 'active')"),
        {"id": new_user_id, "email": "viewer-user@example.com"},
    )
    await async_session.commit()

    membership_id = await add_member(async_session, seeded_org, new_user_id, role="viewer")
    assert membership_id is not None


# ---------------------------------------------------------------------------
# remove_member / cannot remove last owner tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_remove_member(async_session: Any, seeded_org: str, test_user_id: str) -> None:
    """remove_member should remove a non-owner member."""
    from ai_production_os.core.teams import add_member, remove_member

    new_user_id = str(__import__("uuid").uuid4())
    await async_session.execute(
        text("INSERT INTO users (id, email, role, status) VALUES (:id, :email, 'founder', 'active')"),
        {"id": new_user_id, "email": "remove-me@example.com"},
    )
    await async_session.commit()

    await add_member(async_session, seeded_org, new_user_id, role="member")

    # Remove as owner (test_user_id is owner)
    await remove_member(async_session, seeded_org, new_user_id, requester_user_id=test_user_id)

    result = await async_session.execute(
        text("SELECT COUNT(*) FROM org_members WHERE user_id = :uid"),
        {"uid": new_user_id},
    )
    count = result.scalar()
    assert count == 0


@pytest.mark.asyncio
async def test_cannot_remove_last_owner(async_session: Any, seeded_org: str, test_user_id: str) -> None:
    """Cannot remove the last owner from an organization."""
    from ai_production_os.core.teams import remove_member

    # test_user_id is the only owner of seeded_org
    with pytest.raises(ValueError, match="Cannot remove the last owner"):
        await remove_member(async_session, seeded_org, test_user_id, requester_user_id=test_user_id)


@pytest.mark.asyncio
async def test_can_remove_owner_if_others_remain(async_session: Any, seeded_org: str, test_user_id: str) -> None:
    """Can remove an owner if other owners remain."""
    from ai_production_os.core.teams import add_member, remove_member

    new_user_id = str(__import__("uuid").uuid4())
    await async_session.execute(
        text("INSERT INTO users (id, email, role, status) VALUES (:id, :email, 'founder', 'active')"),
        {"id": new_user_id, "email": "co-owner@example.com"},
    )
    await async_session.commit()

    # Add as second owner
    await add_member(async_session, seeded_org, new_user_id, role="owner")

    # Now test_user_id can be removed (another owner remains)
    await remove_member(async_session, seeded_org, test_user_id, requester_user_id=new_user_id)

    # Verify test_user_id was removed
    result = await async_session.execute(
        text("SELECT COUNT(*) FROM org_members WHERE user_id = :uid"),
        {"uid": test_user_id},
    )
    count = result.scalar()
    assert count == 0


# ---------------------------------------------------------------------------
# Role hierarchy tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_role_hierarchy_values() -> None:
    """ROLE_HIERARCHY should have correct ordering."""
    from ai_production_os.core.teams import ROLE_HIERARCHY

    assert ROLE_HIERARCHY["owner"] == 4
    assert ROLE_HIERARCHY["admin"] == 3
    assert ROLE_HIERARCHY["member"] == 2
    assert ROLE_HIERARCHY["viewer"] == 1


@pytest.mark.asyncio
async def test_valid_roles() -> None:
    """VALID_ROLES should contain the expected set."""
    from ai_production_os.core.teams import VALID_ROLES

    assert "owner" in VALID_ROLES
    assert "admin" in VALID_ROLES
    assert "member" in VALID_ROLES
    assert "viewer" in VALID_ROLES
    assert len(VALID_ROLES) == 4


# ---------------------------------------------------------------------------
# update_role tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_role(async_session: Any, seeded_org: str, test_user_id: str) -> None:
    """update_role should change a member's role."""
    from ai_production_os.core.teams import add_member, update_role

    new_user_id = str(__import__("uuid").uuid4())
    await async_session.execute(
        text("INSERT INTO users (id, email, role, status) VALUES (:id, :email, 'founder', 'active')"),
        {"id": new_user_id, "email": "promote@example.com"},
    )
    await async_session.commit()

    await add_member(async_session, seeded_org, new_user_id, role="member")
    await update_role(async_session, seeded_org, new_user_id, "admin", requester_user_id=test_user_id)

    result = await async_session.execute(
        text("SELECT role FROM org_members WHERE user_id = :uid"),
        {"uid": new_user_id},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] == "admin"


@pytest.mark.asyncio
async def test_update_role_invalid(async_session: Any, seeded_org: str) -> None:
    """update_role should reject invalid roles."""
    from ai_production_os.core.teams import update_role

    new_user_id = str(__import__("uuid").uuid4())
    await async_session.execute(
        text("INSERT INTO users (id, email, role, status) VALUES (:id, :email, 'founder', 'active')"),
        {"id": new_user_id, "email": "invalid@example.com"},
    )
    await async_session.commit()

    # First add the user, then try to update to invalid role
    from ai_production_os.core.teams import add_member
    await add_member(async_session, seeded_org, new_user_id, role="member")

    with pytest.raises(ValueError, match="Invalid role"):
        await update_role(async_session, seeded_org, new_user_id, "ninja")


# ---------------------------------------------------------------------------
# Project sharing tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_share_project(async_session: Any, seeded_org: str, test_user_id: str) -> None:
    """share_project should add sharing info to project graph."""
    import json
    from ai_production_os.core.teams import share_project

    # Create a project
    project_id = str(__import__("uuid").uuid4())
    await async_session.execute(
        text(
            "INSERT INTO projects (id, org_id, user_id, name, prompt, status, priority, graph, stack) "
            "VALUES (:id, :org_id, :user_id, 'Share Test', 'prompt', 'draft', 50, '{}', '{}')"
        ),
        {"id": project_id, "org_id": seeded_org, "user_id": test_user_id},
    )
    await async_session.commit()

    share_user_id = str(__import__("uuid").uuid4())
    await share_project(async_session, project_id, share_user_id, permission="read")

    result = await async_session.execute(
        text("SELECT graph FROM projects WHERE id = :pid"),
        {"pid": project_id},
    )
    row = result.fetchone()
    assert row is not None
    graph = json.loads(row[0]) if isinstance(row[0], str) else row[0]
    assert share_user_id in graph.get("shared_with", {})
    assert graph["shared_with"][share_user_id]["permission"] == "read"


@pytest.mark.asyncio
async def test_share_project_invalid_permission(async_session: Any, seeded_project: str) -> None:
    """share_project should reject invalid permissions."""
    from ai_production_os.core.teams import share_project

    with pytest.raises(ValueError, match="Invalid permission"):
        await share_project(async_session, seeded_project, "some-user", permission="superadmin")


@pytest.mark.asyncio
async def test_unshare_project(async_session: Any, seeded_org: str, test_user_id: str) -> None:
    """unshare_project should remove sharing info."""
    import json
    from ai_production_os.core.teams import share_project, unshare_project

    project_id = str(__import__("uuid").uuid4())
    await async_session.execute(
        text(
            "INSERT INTO projects (id, org_id, user_id, name, prompt, status, priority, graph, stack) "
            "VALUES (:id, :org_id, :user_id, 'Unshare Test', 'prompt', 'draft', 50, '{}', '{}')"
        ),
        {"id": project_id, "org_id": seeded_org, "user_id": test_user_id},
    )
    await async_session.commit()

    share_user_id = str(__import__("uuid").uuid4())
    await share_project(async_session, project_id, share_user_id, permission="write")
    await unshare_project(async_session, project_id, share_user_id)

    result = await async_session.execute(
        text("SELECT graph FROM projects WHERE id = :pid"),
        {"pid": project_id},
    )
    row = result.fetchone()
    graph = json.loads(row[0]) if isinstance(row[0], str) else row[0]
    assert share_user_id not in graph.get("shared_with", {})


@pytest.mark.asyncio
async def test_can_user_access_owner(async_session: Any, seeded_org: str, test_user_id: str) -> None:
    """Project owner should have access."""
    from ai_production_os.core.teams import can_user_access

    project_id = str(__import__("uuid").uuid4())
    await async_session.execute(
        text(
            "INSERT INTO projects (id, org_id, user_id, name, prompt, status, priority, graph, stack) "
            "VALUES (:id, :org_id, :user_id, 'Access Test', 'prompt', 'draft', 50, '{}', '{}')"
        ),
        {"id": project_id, "org_id": seeded_org, "user_id": test_user_id},
    )
    await async_session.commit()

    granted, permission = await can_user_access(async_session, test_user_id, project_id)
    assert granted is True
    assert permission == "owner"


@pytest.mark.asyncio
async def test_can_user_access_no_access(async_session: Any, seeded_org: str, test_user_id: str) -> None:
    """User not in org and not shared should not have access."""
    from ai_production_os.core.teams import can_user_access

    project_id = str(__import__("uuid").uuid4())
    other_user_id = str(__import__("uuid").uuid4())
    await async_session.execute(
        text(
            "INSERT INTO projects (id, org_id, user_id, name, prompt, status, priority, graph, stack) "
            "VALUES (:id, :org_id, :user_id, 'Access Test', 'prompt', 'draft', 50, '{}', '{}')"
        ),
        {"id": project_id, "org_id": seeded_org, "user_id": test_user_id},
    )
    await async_session.commit()

    granted, permission = await can_user_access(async_session, other_user_id, project_id)
    assert granted is False
    assert permission is None


@pytest.mark.asyncio
async def test_list_members(async_session: Any, seeded_org: str, test_user_id: str) -> None:
    """list_members should return all org members."""
    from ai_production_os.core.teams import list_members

    members = await list_members(async_session, seeded_org)
    assert len(members) >= 1
    assert any(m["user_id"] == test_user_id for m in members)


@pytest.mark.asyncio
async def test_get_user_role_in_org(async_session: Any, seeded_org: str, test_user_id: str) -> None:
    """get_user_role_in_org should return the user's role."""
    from ai_production_os.core.teams import get_user_role_in_org

    role = await get_user_role_in_org(async_session, seeded_org, test_user_id)
    assert role == "owner"


@pytest.mark.asyncio
async def test_get_user_role_in_org_not_member(async_session: Any, seeded_org: str) -> None:
    """get_user_role_in_org should return None for non-members."""
    from ai_production_os.core.teams import get_user_role_in_org

    role = await get_user_role_in_org(async_session, seeded_org, str(__import__("uuid").uuid4()))
    assert role is None
