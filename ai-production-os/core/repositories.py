"""
Repository layer for AI Production OS.

Provides typed, multi-tenant repository classes for common data access patterns.
All methods use async SQLAlchemy 2.0 patterns.
"""

from __future__ import annotations

import datetime
from typing import Any, Dict, List, Optional, Sequence
from uuid import uuid4

from sqlalchemy import func, select, update, delete
from sqlalchemy.ext.asyncio import AsyncSession

from .models import (
    AuditLog,
    BillingEvent,
    Organization,
    Project,
    ProjectModule,
    Task,
    User,
)


# ============================================================================
# Repository base
# ============================================================================

class BaseRepository:
    """Base class that holds a reference to the async session."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session


# ============================================================================
# User Repository
# ============================================================================

class UserRepository(BaseRepository):
    """Data access for User entities."""

    async def create(
        self,
        email: str,
        password_hash: Optional[str] = None,
        full_name: Optional[str] = None,
        role: str = "founder",
        status: str = "active",
    ) -> User:
        user = User(
            email=email,
            password_hash=password_hash,
            full_name=full_name,
            role=role,
            status=status,
        )
        self.session.add(user)
        await self.session.flush()
        await self.session.refresh(user)
        return user

    async def get_by_email(self, email: str) -> Optional[User]:
        stmt = select(User).where(User.email == email)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_id(self, user_id: str) -> Optional[User]:
        stmt = select(User).where(User.id == user_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def update(
        self,
        user_id: str,
        **kwargs: Any,
    ) -> Optional[User]:
        stmt = select(User).where(User.id == user_id)
        result = await self.session.execute(stmt)
        user = result.scalar_one_or_none()
        if user is None:
            return None
        for key, value in kwargs.items():
            if hasattr(user, key):
                setattr(user, key, value)
        await self.session.flush()
        await self.session.refresh(user)
        return user

    async def list_active(self) -> List[User]:
        stmt = select(User).where(User.status == "active").order_by(User.created_at.desc())
        result = await self.session.execute(stmt)
        return list(result.scalars().all())


# ============================================================================
# Organization Repository
# ============================================================================

class OrganizationRepository(BaseRepository):
    """Data access for Organization entities."""

    async def create(
        self,
        name: str,
        slug: str,
        owner_id: Optional[str] = None,
        plan: str = "free",
    ) -> Organization:
        org = Organization(
            name=name,
            slug=slug,
            owner_id=owner_id,
            plan=plan,
        )
        self.session.add(org)
        await self.session.flush()
        await self.session.refresh(org)
        return org

    async def get_by_id(self, org_id: str) -> Optional[Organization]:
        stmt = select(Organization).where(Organization.id == org_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_slug(self, slug: str) -> Optional[Organization]:
        stmt = select(Organization).where(Organization.slug == slug)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_active(self) -> List[Organization]:
        stmt = select(Organization).where(
            Organization.status == "active"
        ).order_by(Organization.created_at.desc())
        result = await self.session.execute(stmt)
        return list(result.scalars().all())


# ============================================================================
# Project Repository
# ============================================================================

class ProjectRepository(BaseRepository):
    """
    Multi-tenant project repository.
    All queries are scoped by org_id to enforce tenant isolation.
    """

    async def create(
        self,
        org_id: str,
        user_id: str,
        name: str,
        prompt: str,
        priority: int = 50,
        graph: Optional[Dict[str, Any]] = None,
        stack: Optional[Dict[str, Any]] = None,
        budget_monthly: float = 0,
        revenue_target: float = 0,
    ) -> Project:
        project = Project(
            org_id=org_id,
            user_id=user_id,
            name=name,
            prompt=prompt,
            priority=priority,
            graph=graph or {},
            stack=stack or {},
            budget_monthly=budget_monthly,
            revenue_target=revenue_target,
        )
        self.session.add(project)
        await self.session.flush()
        await self.session.refresh(project)
        return project

    async def get(self, project_id: str, org_id: str) -> Optional[Project]:
        """Get a single project, scoped to org_id for tenant isolation."""
        stmt = select(Project).where(
            Project.id == project_id,
            Project.org_id == org_id,
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list(
        self,
        org_id: str,
        user_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[Project]:
        """List projects with optional user and status filters."""
        stmt = select(Project).where(Project.org_id == org_id)

        if user_id is not None:
            stmt = stmt.where(Project.user_id == user_id)
        if status is not None:
            stmt = stmt.where(Project.status == status)

        stmt = stmt.order_by(Project.created_at.desc()).limit(limit).offset(offset)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def count(self, org_id: str, status: Optional[str] = None) -> int:
        """Count projects in an org."""
        stmt = select(func.count(Project.id)).where(Project.org_id == org_id)
        if status is not None:
            stmt = stmt.where(Project.status == status)
        result = await self.session.execute(stmt)
        return result.scalar() or 0

    async def update_status(self, project_id: str, org_id: str, new_status: str) -> Optional[Project]:
        """Update project status (triggers updated_at via database trigger)."""
        stmt = (
            update(Project)
            .where(Project.id == project_id, Project.org_id == org_id)
            .values(status=new_status)
            .returning(Project)
        )
        result = await self.session.execute(stmt)
        project = result.scalar_one_or_none()
        return project

    async def delete(self, project_id: str, org_id: str) -> bool:
        """Delete a project (CASCADE removes modules, tasks, runs, etc.)."""
        stmt = delete(Project).where(
            Project.id == project_id,
            Project.org_id == org_id,
        )
        result = await self.session.execute(stmt)
        return (result.rowcount or 0) > 0


# ============================================================================
# Billing Repository
# ============================================================================

class BillingRepository(BaseRepository):
    """Data access for billing events."""

    async def record_event(
        self,
        org_id: str,
        event_type: str,
        amount: float = 0,
        currency: str = "USD",
        project_id: Optional[str] = None,
        meta: Optional[Dict[str, Any]] = None,
    ) -> BillingEvent:
        event = BillingEvent(
            org_id=org_id,
            project_id=project_id,
            event_type=event_type,
            amount=amount,
            currency=currency,
            meta=meta or {},
        )
        self.session.add(event)
        await self.session.flush()
        await self.session.refresh(event)
        return event

    async def get_monthly_total(self, org_id: str, year: int, month: int) -> float:
        """Get total billing amount for an org in a given month."""
        stmt = select(func.coalesce(func.sum(BillingEvent.amount), 0)).where(
            BillingEvent.org_id == org_id,
            func.extract('year', BillingEvent.created_at) == year,
            func.extract('month', BillingEvent.created_at) == month,
        )
        result = await self.session.execute(stmt)
        return float(result.scalar() or 0)

    async def list_events(
        self,
        org_id: str,
        project_id: Optional[str] = None,
        limit: int = 100,
    ) -> List[BillingEvent]:
        stmt = select(BillingEvent).where(BillingEvent.org_id == org_id)
        if project_id is not None:
            stmt = stmt.where(BillingEvent.project_id == project_id)
        stmt = stmt.order_by(BillingEvent.created_at.desc()).limit(limit)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())


# ============================================================================
# Audit Repository (thin wrapper, see core/audit.py for higher-level API)
# ============================================================================

class AuditRepository(BaseRepository):
    """Data access for audit log entries."""

    async def log(
        self,
        action: str,
        resource_type: str,
        org_id: Optional[str] = None,
        user_id: Optional[str] = None,
        resource_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> AuditLog:
        entry = AuditLog(
            org_id=org_id,
            user_id=user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            details=details or {},
        )
        self.session.add(entry)
        await self.session.flush()
        return entry

    async def list_entries(
        self,
        org_id: Optional[str] = None,
        user_id: Optional[str] = None,
        resource_type: Optional[str] = None,
        limit: int = 100,
    ) -> List[AuditLog]:
        stmt = select(AuditLog)
        if org_id is not None:
            stmt = stmt.where(AuditLog.org_id == org_id)
        if user_id is not None:
            stmt = stmt.where(AuditLog.user_id == user_id)
        if resource_type is not None:
            stmt = stmt.where(AuditLog.resource_type == resource_type)
        stmt = stmt.order_by(AuditLog.created_at.desc()).limit(limit)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
