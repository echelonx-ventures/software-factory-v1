"""
Projects router - updated to use unified production schema with PostgreSQL.

Replaces legacy raw psycopg2 calls with the async repository layer and audit logging.
"""

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel, Field
from typing import Optional
import uuid

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from auth import get_current_user

from core.database import get_db_session
from core.repositories import ProjectRepository, BillingRepository
from core.audit import AuditLogger
from core.query_cache import invalidate_project_cache, invalidate_project_detail
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/projects", tags=["projects"])


class ProjectCreate(BaseModel):
    name: str = Field(..., max_length=256)
    prompt: str = Field(..., max_length=5000)
    org_id: str = "default"
    user_id: str = "default"
    stack_frontend: str = "Next.js"
    stack_backend: str = "FastAPI"
    stack_db: str = "PostgreSQL"
    stack_workers: str = "Python"
    stack_models: str = "Ollama"
    stack_queue: str = "Redis"


@router.post("")
async def create_project(
    payload: ProjectCreate,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
):
    """Create a new project with the production schema."""
    org_id = user.get("org_id", payload.org_id)
    user_id = user.get("id", payload.user_id)

    stack = {
        "frontend": payload.stack_frontend,
        "backend": payload.stack_backend,
        "db": payload.stack_db,
        "workers": payload.stack_workers,
        "models": payload.stack_models,
        "queue": payload.stack_queue,
    }

    graph = {
        "nodes": [
            {"seq": 1, "module": "planning", "model": "phi4"},
            {"seq": 2, "module": "database", "model": "deepseek-coder:6.7b"},
            {"seq": 3, "module": "backend", "model": "codestral"},
            {"seq": 4, "module": "frontend", "model": "qwen3-coder-next"},
            {"seq": 5, "module": "qa", "model": "llama3:8b"},
            {"seq": 6, "module": "review", "model": "phi4"},
            {"seq": 7, "module": "release", "model": "phi4"},
        ]
    }

    repo = ProjectRepository(session)
    project = await repo.create(
        org_id=org_id,
        user_id=user_id,
        name=payload.name,
        prompt=payload.prompt,
        graph=graph,
        stack=stack,
    )

    # Audit log the creation
    audit = AuditLogger(session)
    await audit.log_create(
        resource_type="project",
        resource_id=str(project.id),
        org_id=org_id,
        user_id=user_id,
        details={"name": project.name, "graph_nodes": len(graph["nodes"])},
    )

    # Invalidate project list cache for this org
    invalidate_project_cache(org_id)

    return {"ok": True, "id": str(project.id)}


@router.get("")
async def list_projects(
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    status: Optional[str] = None,
):
    """List projects with multi-tenant filtering."""
    org_id = user.get("org_id", "default")
    user_id = user.get("id")

    repo = ProjectRepository(session)
    projects = await repo.list(
        org_id=org_id,
        user_id=user_id,
        status=status,
    )
    return [
        {
            "id": str(p.id),
            "name": p.name,
            "status": p.status,
            "created_at": str(p.created_at),
        }
        for p in projects
    ]


@router.get("/{pid}")
async def get_project(
    pid: str,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
):
    """Get a single project by ID, scoped to org."""
    org_id = user.get("org_id", "default")

    repo = ProjectRepository(session)
    project = await repo.get(project_id=pid, org_id=org_id)

    if not project:
        raise HTTPException(404, "Not found")

    return {
        "id": str(project.id),
        "name": project.name,
        "prompt": project.prompt,
        "status": project.status,
        "graph": project.graph,
        "stack": project.stack,
        "budget_monthly": float(project.budget_monthly),
        "revenue_target": float(project.revenue_target),
        "created_at": str(project.created_at),
        "updated_at": str(project.updated_at),
    }


@router.patch("/{pid}/status")
async def update_project_status(
    pid: str,
    new_status: str,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
):
    """Update a project's status with audit logging."""
    org_id = user.get("org_id", "default")
    user_id = user.get("id", "default")

    repo = ProjectRepository(session)
    project = await repo.update_status(project_id=pid, org_id=org_id, new_status=new_status)

    if not project:
        raise HTTPException(404, "Project not found")

    audit = AuditLogger(session)
    await audit.log_update(
        resource_type="project",
        resource_id=pid,
        org_id=org_id,
        user_id=user_id,
        changes={"status": new_status},
    )

    # Invalidate project caches
    invalidate_project_cache(org_id)
    invalidate_project_detail(pid)

    return {"ok": True, "id": str(project.id), "status": project.status}


@router.delete("/{pid}")
async def delete_project(
    pid: str,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
):
    """Delete a project with audit logging."""
    org_id = user.get("org_id", "default")
    user_id = user.get("id", "default")

    repo = ProjectRepository(session)
    deleted = await repo.delete(project_id=pid, org_id=org_id)

    if not deleted:
        raise HTTPException(404, "Project not found")

    audit = AuditLogger(session)
    await audit.log_delete(
        resource_type="project",
        resource_id=pid,
        org_id=org_id,
        user_id=user_id,
    )

    # Invalidate project caches
    invalidate_project_cache(org_id)
    invalidate_project_detail(pid)

    return {"ok": True, "id": pid}
