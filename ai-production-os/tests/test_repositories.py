"""
Unit tests for repository layer in core.repositories.

Tests CRUD operations, org_id scoping, and all repository classes.
"""

from __future__ import annotations

from typing import Any

import pytest


# ---------------------------------------------------------------------------
# ProjectRepository tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_project_repo_create(async_session: Any, seeded_org: str, test_user_id: str) -> None:
    """ProjectRepository.create should create a project and return it."""
    from ai_production_os.core.repositories import ProjectRepository

    repo = ProjectRepository(async_session)
    project = await repo.create(
        org_id=seeded_org,
        user_id=test_user_id,
        name="Repo Test Project",
        prompt="Build an app",
    )
    assert project.id is not None
    assert project.name == "Repo Test Project"
    assert project.org_id == seeded_org
    assert project.status == "draft"


@pytest.mark.asyncio
async def test_project_repo_get(async_session: Any, seeded_org: str, test_user_id: str) -> None:
    """ProjectRepository.get should retrieve a project by ID and org_id."""
    from ai_production_os.core.repositories import ProjectRepository

    repo = ProjectRepository(async_session)
    project = await repo.create(
        org_id=seeded_org,
        user_id=test_user_id,
        name="Get Test",
        prompt="Test prompt",
    )

    fetched = await repo.get(project_id=str(project.id), org_id=seeded_org)
    assert fetched is not None
    assert fetched.name == "Get Test"


@pytest.mark.asyncio
async def test_project_repo_list(async_session: Any, seeded_org: str, test_user_id: str) -> None:
    """ProjectRepository.list should return all projects for an org."""
    from ai_production_os.core.repositories import ProjectRepository

    repo = ProjectRepository(async_session)
    await repo.create(org_id=seeded_org, user_id=test_user_id, name="P1", prompt="a")
    await repo.create(org_id=seeded_org, user_id=test_user_id, name="P2", prompt="b")

    projects = await repo.list(org_id=seeded_org)
    assert len(projects) >= 2


@pytest.mark.asyncio
async def test_project_repo_count(async_session: Any, seeded_org: str, test_user_id: str) -> None:
    """ProjectRepository.count should return accurate project count."""
    from ai_production_os.core.repositories import ProjectRepository

    repo = ProjectRepository(async_session)
    await repo.create(org_id=seeded_org, user_id=test_user_id, name="Count1", prompt="a")
    await repo.create(org_id=seeded_org, user_id=test_user_id, name="Count2", prompt="b")

    count = await repo.count(org_id=seeded_org)
    assert count >= 2


@pytest.mark.asyncio
async def test_project_repo_update_status(
    async_session: Any, seeded_org: str, test_user_id: str
) -> None:
    """ProjectRepository.update_status should update the project status."""
    from ai_production_os.core.repositories import ProjectRepository

    repo = ProjectRepository(async_session)
    project = await repo.create(org_id=seeded_org, user_id=test_user_id, name="StatusTest", prompt="a")

    updated = await repo.update_status(
        project_id=str(project.id), org_id=seeded_org, new_status="building"
    )
    assert updated is not None
    assert updated.status == "building"


@pytest.mark.asyncio
async def test_project_repo_delete(async_session: Any, seeded_org: str, test_user_id: str) -> None:
    """ProjectRepository.delete should remove the project."""
    from ai_production_os.core.repositories import ProjectRepository

    repo = ProjectRepository(async_session)
    project = await repo.create(org_id=seeded_org, user_id=test_user_id, name="DelTest", prompt="a")

    deleted = await repo.delete(project_id=str(project.id), org_id=seeded_org)
    assert deleted is True

    # Verify it's gone
    fetched = await repo.get(project_id=str(project.id), org_id=seeded_org)
    assert fetched is None


@pytest.mark.asyncio
async def test_project_repo_delete_not_found(
    async_session: Any, seeded_org: str, test_user_id: str
) -> None:
    """ProjectRepository.delete should return False for non-existent project."""
    from ai_production_os.core.repositories import ProjectRepository
    import uuid

    repo = ProjectRepository(async_session)
    deleted = await repo.delete(
        project_id=str(uuid.uuid4()), org_id=seeded_org
    )
    assert deleted is False


# ---------------------------------------------------------------------------
# org_id scoping tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_project_repo_org_scoping(async_session: Any, test_user_id: str) -> None:
    """Cannot see projects from other orgs."""
    from ai_production_os.core.repositories import ProjectRepository

    # Create two orgs
    org1_id = str(__import__("uuid").uuid4())
    org2_id = str(__import__("uuid").uuid4())

    await async_session.execute(
        __import__("sqlalchemy").text(
            "INSERT INTO organizations (id, name, slug, owner_id, plan, status) "
            "VALUES (:id, :name, :slug, :owner, 'starter', 'active')"
        ),
        {"id": org1_id, "name": "Org1", "slug": "org1", "owner": test_user_id},
    )
    await async_session.execute(
        __import__("sqlalchemy").text(
            "INSERT INTO organizations (id, name, slug, owner_id, plan, status) "
            "VALUES (:id, :name, :slug, :owner, 'starter', 'active')"
        ),
        {"id": org2_id, "name": "Org2", "slug": "org2", "owner": test_user_id},
    )
    await async_session.commit()

    repo = ProjectRepository(async_session)
    project = await repo.create(org_id=org1_id, user_id=test_user_id, name="Org1 Project", prompt="a")

    # Try to get project from org2
    fetched = await repo.get(project_id=str(project.id), org_id=org2_id)
    assert fetched is None  # Should not be visible


# ---------------------------------------------------------------------------
# UserRepository tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_user_repo_create(async_session: Any) -> None:
    """UserRepository.create should create a user."""
    from ai_production_os.core.repositories import UserRepository

    repo = UserRepository(async_session)
    user = await repo.create(
        email="repo-user@example.com",
        full_name="Repo User",
        role="founder",
    )
    assert user.id is not None
    assert user.email == "repo-user@example.com"
    assert user.full_name == "Repo User"


@pytest.mark.asyncio
async def test_user_repo_get_by_email(async_session: Any) -> None:
    """UserRepository.get_by_email should return the user."""
    from ai_production_os.core.repositories import UserRepository

    repo = UserRepository(async_session)
    await repo.create(email="lookup@example.com", full_name="Lookup User")

    user = await repo.get_by_email("lookup@example.com")
    assert user is not None
    assert user.full_name == "Lookup User"


@pytest.mark.asyncio
async def test_user_repo_get_by_email_not_found(async_session: Any) -> None:
    """UserRepository.get_by_email should return None for missing user."""
    from ai_production_os.core.repositories import UserRepository

    repo = UserRepository(async_session)
    user = await repo.get_by_email("noone@example.com")
    assert user is None


@pytest.mark.asyncio
async def test_user_repo_update(async_session: Any) -> None:
    """UserRepository.update should modify user fields."""
    from ai_production_os.core.repositories import UserRepository

    repo = UserRepository(async_session)
    user = await repo.create(email="update@example.com", full_name="Old Name")

    updated = await repo.update(str(user.id), full_name="New Name")
    assert updated is not None
    assert updated.full_name == "New Name"


@pytest.mark.asyncio
async def test_user_repo_list_active(async_session: Any) -> None:
    """UserRepository.list_active should return active users."""
    from ai_production_os.core.repositories import UserRepository

    repo = UserRepository(async_session)
    await repo.create(email="active1@example.com")
    await repo.create(email="active2@example.com")

    users = await repo.list_active()
    assert len(users) >= 2


# ---------------------------------------------------------------------------
# OrganizationRepository tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_org_repo_create(async_session: Any, test_user_id: str) -> None:
    """OrganizationRepository.create should create an org."""
    from ai_production_os.core.repositories import OrganizationRepository

    repo = OrganizationRepository(async_session)
    org = await repo.create(
        name="Repo Org",
        slug="repo-org",
        owner_id=test_user_id,
        plan="growth",
    )
    assert org.id is not None
    assert org.name == "Repo Org"
    assert org.plan == "growth"


@pytest.mark.asyncio
async def test_org_repo_get_by_id(async_session: Any, test_user_id: str) -> None:
    """OrganizationRepository.get_by_id should return the org."""
    from ai_production_os.core.repositories import OrganizationRepository

    repo = OrganizationRepository(async_session)
    org = await repo.create(name="Find Me", slug="find-me", owner_id=test_user_id)

    fetched = await repo.get_by_id(str(org.id))
    assert fetched is not None
    assert fetched.name == "Find Me"


@pytest.mark.asyncio
async def test_org_repo_get_by_slug(async_session: Any, test_user_id: str) -> None:
    """OrganizationRepository.get_by_slug should return the org."""
    from ai_production_os.core.repositories import OrganizationRepository

    repo = OrganizationRepository(async_session)
    await repo.create(name="Slug Org", slug="slug-org", owner_id=test_user_id)

    org = await repo.get_by_slug("slug-org")
    assert org is not None
    assert org.name == "Slug Org"


@pytest.mark.asyncio
async def test_org_repo_list_active(async_session: Any, test_user_id: str) -> None:
    """OrganizationRepository.list_active should return active orgs."""
    from ai_production_os.core.repositories import OrganizationRepository

    repo = OrganizationRepository(async_session)
    await repo.create(name="Active Org", slug="active-org", owner_id=test_user_id)

    orgs = await repo.list_active()
    assert len(orgs) >= 1


# ---------------------------------------------------------------------------
# BillingRepository tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_billing_repo_record_event(async_session: Any, seeded_org: str) -> None:
    """BillingRepository.record_event should create a billing event."""
    from ai_production_os.core.repositories import BillingRepository

    repo = BillingRepository(async_session)
    event = await repo.record_event(
        org_id=seeded_org,
        event_type="build",
        amount=2.50,
        meta={"module": "backend"},
    )
    assert event.id is not None
    assert event.event_type == "build"
    assert float(event.amount) == 2.50


@pytest.mark.asyncio
async def test_billing_repo_list_events(async_session: Any, seeded_org: str) -> None:
    """BillingRepository.list_events should return events for an org."""
    from ai_production_os.core.repositories import BillingRepository

    repo = BillingRepository(async_session)
    await repo.record_event(org_id=seeded_org, event_type="api_call")
    await repo.record_event(org_id=seeded_org, event_type="build", amount=1.0)

    events = await repo.list_events(org_id=seeded_org)
    assert len(events) >= 2


@pytest.mark.asyncio
async def test_billing_repo_get_monthly_total(async_session: Any, seeded_org: str) -> None:
    """BillingRepository.get_monthly_total should sum amounts for a month."""
    from ai_production_os.core.repositories import BillingRepository
    from datetime import datetime

    repo = BillingRepository(async_session)
    await repo.record_event(org_id=seeded_org, event_type="build", amount=5.0)
    await repo.record_event(org_id=seeded_org, event_type="build", amount=3.5)

    now = datetime.now()
    total = await repo.get_monthly_total(seeded_org, now.year, now.month)
    assert total == pytest.approx(8.5)
