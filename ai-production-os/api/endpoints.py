"""
Project Management API Endpoints for AI Production OS.

Full CRUD with validation, billing integration, RBAC checks,
webhook firing, and artifact management.

Routes:
- GET    /projects              - list projects (filtered by user/org)
- POST   /projects              - create project (with validation)
- GET    /projects/{id}         - get project details
- PUT    /projects/{id}         - update project
- DELETE /projects/{id}         - delete project (soft delete)
- POST   /projects/{id}/build   - trigger rebuild
- GET    /projects/{id}/status  - get build status
- GET    /projects/{id}/artifacts - list artifacts
- GET    /projects/{id}/download - download as zip (with path validation)
- GET    /projects/{id}/cost    - get build cost
- GET    /projects/{id}/audit-log - get audit trail
"""

from __future__ import annotations

import io
import json
import os
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from core.database import get_db_session
from core.billing import check_quota, record_build
from core.rbac import (
    can_create_project,
    can_delete_project,
    can_edit_project,
    verify_project_access,
)
from core.template_engine import apply_template, get_template
from core.webhooks import fire_event
from core.query_cache import (
    invalidate_project_cache,
    invalidate_project_detail,
    invalidate_dashboard_caches,
    invalidate_cost_caches,
    invalidate_qa_caches,
)

logger = structlog.get_logger("projects_api")

router = APIRouter(prefix="/projects", tags=["projects"])

# ---------------------------------------------------------------------------
# Output directory (where build artifacts are stored)
# ---------------------------------------------------------------------------

OUTPUTS_DIR = Path(os.getenv("OUTPUTS_DIR", "/tmp/ai-os-outputs"))

# ---------------------------------------------------------------------------
# Request/Response models
# ---------------------------------------------------------------------------


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    prompt: str = Field(..., min_length=1)
    org_id: str
    template: Optional[str] = None
    priority: int = Field(default=50, ge=1, le=100)
    stack_frontend: Optional[str] = "Next.js"
    stack_backend: Optional[str] = "FastAPI"
    stack_db: Optional[str] = "PostgreSQL"
    stack_workers: Optional[str] = "Python"
    stack_models: Optional[str] = "Ollama"
    stack_queue: Optional[str] = "Redis"

    @field_validator("name")
    @classmethod
    def name_no_blank(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("Name cannot be blank")
        return stripped


class ProjectUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=200)
    prompt: Optional[str] = None
    priority: Optional[int] = Field(None, ge=1, le=100)
    status: Optional[str] = None
    stack: Optional[Dict[str, Any]] = None


class ProjectResponse(BaseModel):
    id: str
    name: str
    org_id: str
    user_id: str
    prompt: str
    status: str
    priority: int
    graph: Optional[Dict[str, Any]] = None
    stack: Optional[Dict[str, Any]] = None
    created_at: str
    updated_at: str


class BuildStatusResponse(BaseModel):
    project_id: str
    status: str
    current_module: Optional[str] = None
    progress_percent: float
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    total_modules: int
    completed_modules: int


class ArtifactResponse(BaseModel):
    id: str
    artifact_type: str
    file_path: str
    checksum: Optional[str] = None
    created_at: str


class CostResponse(BaseModel):
    project_id: str
    subscription_cost: float = 0.0
    usage_cost: float = 0.0
    total_cost: float = 0.0
    plan: str = "starter"
    breakdown: Optional[Dict[str, Any]] = None


class AuditLogEntry(BaseModel):
    id: str
    user_id: Optional[str] = None
    action: str
    resource_type: str
    resource_id: Optional[str] = None
    details: Optional[Dict[str, Any]] = None
    created_at: str


# ---------------------------------------------------------------------------
# Helper: build stack JSON
# ---------------------------------------------------------------------------

def _build_stack(payload: ProjectCreate) -> Dict[str, str]:
    return {
        "frontend": payload.stack_frontend or "Next.js",
        "backend": payload.stack_backend or "FastAPI",
        "database": payload.stack_db or "PostgreSQL",
        "workers": payload.stack_workers or "Python",
        "models": payload.stack_models or "Ollama",
        "queue": payload.stack_queue or "Redis",
    }


def _build_default_graph(template_name: Optional[str] = None) -> Dict[str, Any]:
    """Build the default execution graph if no template is applied."""
    if template_name:
        tpl = get_template(template_name)
        if tpl:
            return {"nodes": tpl["modules"]}

    return {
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


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.get("", response_model=List[ProjectResponse])
async def list_projects(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
    org_id: Optional[str] = Query(None, description="Filter by organization"),
    status: Optional[str] = Query(None, description="Filter by status"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> List[ProjectResponse]:
    """List projects, optionally filtered by org and status."""
    user_id = user["user_id"]
    conditions = []
    params: dict[str, Any] = {"limit": limit, "offset": offset}

    # If org_id is provided, filter by it
    if org_id:
        conditions.append("p.org_id = :org_id")
        params["org_id"] = uuid.UUID(org_id)
    else:
        # Otherwise show projects the user owns or has access to
        conditions.append("(p.user_id = :user_id OR EXISTS (SELECT 1 FROM org_members om WHERE om.org_id = p.org_id AND om.user_id = :user_id))")
        params["user_id"] = uuid.UUID(user_id)

    if status:
        conditions.append("p.status = :status")
        params["status"] = status

    where_clause = " AND ".join(conditions) if conditions else "1=1"

    result = await session.execute(
        text(
            f"SELECT p.id, p.name, p.org_id, p.user_id, p.prompt, p.status, "
            f"p.priority, p.graph, p.stack, p.created_at, p.updated_at "
            f"FROM projects p WHERE {where_clause} "
            f"ORDER BY p.created_at DESC LIMIT :limit OFFSET :offset"
        ),
        params,
    )

    rows = result.fetchall()
    return [
        ProjectResponse(
            id=str(row[0]),
            name=row[1],
            org_id=str(row[2]),
            user_id=str(row[3]),
            prompt=row[4],
            status=row[5],
            priority=row[6],
            graph=row[7],
            stack=row[8],
            created_at=str(row[9]),
            updated_at=str(row[10]),
        )
        for row in rows
    ]


@router.post("", response_model=ProjectResponse, status_code=201)
async def create_project(
    payload: ProjectCreate,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> ProjectResponse:
    """Create a new project with validation, quota check, and billing."""
    user_id = user["user_id"]

    # Check permission + quota
    if not await can_create_project(session, user_id, payload.org_id):
        raise HTTPException(
            status_code=403,
            detail="Cannot create project: insufficient permissions or quota exceeded",
        )

    pid = str(uuid.uuid4())
    graph = _build_default_graph(payload.template)
    stack = _build_stack(payload)

    # Apply template if specified
    if payload.template:
        project_dict = {"prompt": payload.prompt, "graph": graph, "stack": stack}
        try:
            project_dict = apply_template(project_dict, payload.template)
            graph = project_dict.get("graph", graph)
            stack = project_dict.get("stack", stack)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    try:
        await session.execute(
            text(
                "INSERT INTO projects (id, org_id, user_id, name, prompt, status, priority, graph, stack) "
                "VALUES (:id, :org_id, :user_id, :name, :prompt, :status, :priority, :graph, :stack)"
            ),
            {
                "id": uuid.UUID(pid),
                "org_id": uuid.UUID(payload.org_id),
                "user_id": uuid.UUID(user_id),
                "name": payload.name,
                "prompt": payload.prompt,
                "status": "draft",
                "priority": payload.priority,
                "graph": json.dumps(graph),
                "stack": json.dumps(stack),
            },
        )

        # Audit log
        await session.execute(
            text(
                "INSERT INTO audit_logs (org_id, user_id, action, resource_type, resource_id, details) "
                "VALUES (:org_id, :user_id, :action, :resource_type, :resource_id, :details)"
            ),
            {
                "org_id": uuid.UUID(payload.org_id),
                "user_id": uuid.UUID(user_id),
                "action": "project_created",
                "resource_type": "project",
                "resource_id": uuid.UUID(pid),
                "details": json.dumps({"name": payload.name}),
            },
        )

        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status_code=409, detail="Project creation failed (duplicate)")

    # Fire webhook
    await fire_event(
        session,
        "project.created",
        {"project_id": pid, "name": payload.name, "org_id": payload.org_id},
        org_id=payload.org_id,
    )

    # Invalidate project list and dashboard caches for the org
    invalidate_project_cache(payload.org_id)

    return ProjectResponse(
        id=pid,
        name=payload.name,
        org_id=payload.org_id,
        user_id=user_id,
        prompt=payload.prompt,
        status="draft",
        priority=payload.priority,
        graph=graph,
        stack=stack,
        created_at=datetime.now(timezone.utc).isoformat(),
        updated_at=datetime.now(timezone.utc).isoformat(),
    )


@router.get("/{project_id}", response_model=ProjectResponse)
async def get_project(
    project_id: str,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> ProjectResponse:
    """Get a single project by ID."""
    user_id = user["user_id"]
    await verify_project_access(session, user_id, project_id, minimum_role="viewer")

    result = await session.execute(
        text(
            "SELECT id, org_id, user_id, name, prompt, status, priority, graph, stack, created_at, updated_at "
            "FROM projects WHERE id = :pid"
        ),
        {"pid": uuid.UUID(project_id)},
    )
    row = result.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Project not found")

    return ProjectResponse(
        id=str(row[0]),
        org_id=str(row[1]),
        user_id=str(row[2]),
        name=row[3],
        prompt=row[4],
        status=row[5],
        priority=row[6],
        graph=row[7],
        stack=row[8],
        created_at=str(row[9]),
        updated_at=str(row[10]),
    )


@router.put("/{project_id}", response_model=ProjectResponse)
async def update_project(
    project_id: str,
    payload: ProjectUpdate,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> ProjectResponse:
    """Update a project (name, prompt, priority, status, stack)."""
    user_id = user["user_id"]
    await verify_project_access(session, user_id, project_id, minimum_role="member")

    # Build update fields
    updates: dict[str, Any] = {}
    if payload.name is not None:
        updates["name"] = payload.name
    if payload.prompt is not None:
        updates["prompt"] = payload.prompt
    if payload.priority is not None:
        updates["priority"] = payload.priority
    if payload.status is not None:
        updates["status"] = payload.status
    if payload.stack is not None:
        updates["stack"] = json.dumps(payload.stack)

    if not updates:
        # Fetch and return existing project
        result = await session.execute(
            text(
                "SELECT id, org_id, user_id, name, prompt, status, priority, graph, stack, created_at, updated_at "
                "FROM projects WHERE id = :pid"
            ),
            {"pid": uuid.UUID(project_id)},
        )
        row = result.fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return ProjectResponse(
            id=str(row[0]), org_id=str(row[1]), user_id=str(row[2]),
            name=row[3], prompt=row[4], status=row[5], priority=row[6],
            graph=row[7], stack=row[8],
            created_at=str(row[9]), updated_at=str(row[10]),
        )

    updates["updated_at"] = datetime.now(timezone.utc)
    set_clause = ", ".join(f"{k} = :{k}" for k in updates)
    updates["pid"] = uuid.UUID(project_id)

    await session.execute(
        text(f"UPDATE projects SET {set_clause} WHERE id = :pid"),
        updates,
    )

    # Audit log
    await session.execute(
        text(
            "INSERT INTO audit_logs (org_id, user_id, action, resource_type, resource_id, details) "
            "VALUES (:org_id, :user_id, :action, :resource_type, :resource_id, :details)"
        ),
        {
            "org_id": None,  # Will be resolved below
            "user_id": uuid.UUID(user_id),
            "action": "project_updated",
            "resource_type": "project",
            "resource_id": uuid.UUID(project_id),
            "details": json.dumps({"updated_fields": list(updates.keys())}),
        },
    )

    await session.commit()

    # Invalidate project detail and dashboard caches
    invalidate_project_detail(project_id)
    invalidate_dashboard_caches()

    # Fetch updated project
    result = await session.execute(
        text(
            "SELECT id, org_id, user_id, name, prompt, status, priority, graph, stack, created_at, updated_at "
            "FROM projects WHERE id = :pid"
        ),
        {"pid": uuid.UUID(project_id)},
    )
    row = result.fetchone()
    return ProjectResponse(
        id=str(row[0]), org_id=str(row[1]), user_id=str(row[2]),
        name=row[3], prompt=row[4], status=row[5], priority=row[6],
        graph=row[7], stack=row[8],
        created_at=str(row[9]), updated_at=str(row[10]),
    )


@router.delete("/{project_id}")
async def delete_project(
    project_id: str,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> dict:
    """Soft-delete a project (sets status to 'deleted')."""
    user_id = user["user_id"]

    if not await can_delete_project(session, user_id, project_id):
        raise HTTPException(
            status_code=403,
            detail="Only the project owner or org admins can delete a project",
        )

    await session.execute(
        text("UPDATE projects SET status = 'deleted', updated_at = :now WHERE id = :pid"),
        {"pid": uuid.UUID(project_id), "now": datetime.now(timezone.utc)},
    )

    # Audit log
    result = await session.execute(
        text("SELECT org_id FROM projects WHERE id = :pid"),
        {"pid": uuid.UUID(project_id)},
    )
    row = result.fetchone()
    org_id = str(row[0]) if row else None

    await session.execute(
        text(
            "INSERT INTO audit_logs (org_id, user_id, action, resource_type, resource_id, details) "
            "VALUES (:org_id, :user_id, :action, :resource_type, :resource_id, :details)"
        ),
        {
            "org_id": uuid.UUID(org_id) if org_id else None,
            "user_id": uuid.UUID(user_id),
            "action": "project_deleted",
            "resource_type": "project",
            "resource_id": uuid.UUID(project_id),
            "details": "{}",
        },
    )

    await session.commit()

    # Invalidate project caches for this org
    if org_id:
        invalidate_project_cache(org_id)
    invalidate_project_detail(project_id)

    return {"ok": True, "message": f"Project {project_id} deleted"}


@router.post("/{project_id}/build")
async def trigger_build(
    project_id: str,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> dict:
    """Trigger a rebuild for the project."""
    user_id = user["user_id"]
    await verify_project_access(session, user_id, project_id, minimum_role="member")

    # Get project details
    result = await session.execute(
        text("SELECT org_id, status FROM projects WHERE id = :pid"),
        {"pid": uuid.UUID(project_id)},
    )
    row = result.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Project not found")

    org_id = str(row[0])
    current_status = row[1]

    if current_status in ("building",):
        raise HTTPException(status_code=409, detail="Project is already building")

    # Check build quota
    quota = await check_quota(session, org_id, resource="builds")
    if not quota["allowed"]:
        raise HTTPException(
            status_code=429,
            detail=f"Build quota exceeded (used {quota['used']}/{quota['limit']})",
        )

    # Update status to 'building'
    await session.execute(
        text("UPDATE projects SET status = 'building', updated_at = :now WHERE id = :pid"),
        {"pid": uuid.UUID(project_id), "now": datetime.now(timezone.utc)},
    )

    # Record build billing event (placeholder - real token cost from worker)
    await record_build(session, org_id, token_cost=0, build_duration_ms=0, project_id=project_id)

    # Audit log
    await session.execute(
        text(
            "INSERT INTO audit_logs (org_id, user_id, action, resource_type, resource_id, details) "
            "VALUES (:org_id, :user_id, :action, :resource_type, :resource_id, :details)"
        ),
        {
            "org_id": uuid.UUID(org_id),
            "user_id": uuid.UUID(user_id),
            "action": "build_triggered",
            "resource_type": "project",
            "resource_id": uuid.UUID(project_id),
            "details": "{}",
        },
    )

    await session.commit()

    # Fire webhook
    await fire_event(
        session,
        "build.started",
        {"project_id": project_id, "org_id": org_id},
        org_id=org_id,
    )

    # Invalidate project detail and dashboard caches
    invalidate_project_detail(project_id)
    invalidate_dashboard_caches()

    return {"ok": True, "project_id": project_id, "status": "building"}


@router.get("/{project_id}/status")
async def get_build_status(
    project_id: str,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> BuildStatusResponse:
    """Get the current build status and progress."""
    user_id = user["user_id"]
    await verify_project_access(session, user_id, project_id, minimum_role="viewer")

    result = await session.execute(
        text("SELECT status FROM projects WHERE id = :pid"),
        {"pid": uuid.UUID(project_id)},
    )
    row = result.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Project not found")

    status = row[0]

    # Get module progress
    modules_result = await session.execute(
        text(
            "SELECT COUNT(*), COUNT(CASE WHEN status = 'done' THEN 1 END), "
            "MIN(CASE WHEN status NOT IN ('done', 'failed') THEN module_key END) "
            "FROM project_modules WHERE project_id = :pid"
        ),
        {"pid": uuid.UUID(project_id)},
    )
    mod_row = modules_result.fetchone()
    total = mod_row[0] if mod_row else 0
    completed = mod_row[1] if mod_row else 0
    current = mod_row[2]

    progress = (completed / total * 100) if total > 0 else 0.0

    # Get timestamps from agent_runs
    runs_result = await session.execute(
        text(
            "SELECT MIN(created_at), MAX(created_at) FROM agent_runs WHERE project_id = :pid"
        ),
        {"pid": uuid.UUID(project_id)},
    )
    run_row = runs_result.fetchone()

    return BuildStatusResponse(
        project_id=project_id,
        status=status,
        current_module=current,
        progress_percent=round(progress, 1),
        started_at=str(run_row[0]) if run_row and run_row[0] else None,
        finished_at=str(run_row[1]) if run_row and run_row[1] else None,
        total_modules=total,
        completed_modules=completed,
    )


@router.get("/{project_id}/artifacts", response_model=List[ArtifactResponse])
async def list_artifacts(
    project_id: str,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> List[ArtifactResponse]:
    """List all artifacts for a project."""
    user_id = user["user_id"]
    await verify_project_access(session, user_id, project_id, minimum_role="viewer")

    result = await session.execute(
        text(
            "SELECT id, artifact_type, file_path, checksum, created_at "
            "FROM artifacts WHERE project_id = :pid ORDER BY created_at"
        ),
        {"pid": uuid.UUID(project_id)},
    )

    return [
        ArtifactResponse(
            id=str(row[0]),
            artifact_type=row[1],
            file_path=row[2],
            checksum=row[3],
            created_at=str(row[4]),
        )
        for row in result.fetchall()
    ]


@router.get("/{project_id}/download")
async def download_project(
    project_id: str,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> Response:
    """Download project artifacts as a zip file, with path validation."""
    user_id = user["user_id"]
    await verify_project_access(session, user_id, project_id, minimum_role="viewer")

    # Get artifacts
    result = await session.execute(
        text("SELECT file_path FROM artifacts WHERE project_id = :pid"),
        {"pid": uuid.UUID(project_id)},
    )
    rows = result.fetchall()

    if not rows:
        raise HTTPException(status_code=404, detail="No artifacts found for this project")

    # Create zip in memory
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for (file_path,) in rows:
            # Validate path - prevent directory traversal
            safe_path = Path(file_path)
            resolved = (OUTPUTS_DIR / safe_path).resolve()
            if not str(resolved).startswith(str(OUTPUTS_DIR.resolve())):
                logger.warning("path_traversal_attempt", path=file_path, project_id=project_id)
                continue

            if resolved.exists() and resolved.is_file():
                # Use safe relative path inside the zip
                arcname = str(safe_path.name)
                zf.write(str(resolved), arcname=arcname)

    zip_buffer.seek(0)

    return Response(
        content=zip_buffer.read(),
        media_type="application/zip",
        headers={
            "Content-Disposition": f"attachment; filename=project-{project_id}.zip"
        },
    )


@router.get("/{project_id}/cost")
async def get_project_cost(
    project_id: str,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> CostResponse:
    """Get the build cost for a project."""
    user_id = user["user_id"]
    await verify_project_access(session, user_id, project_id, minimum_role="viewer")

    # Get project org
    result = await session.execute(
        text("SELECT org_id FROM projects WHERE id = :pid"),
        {"pid": uuid.UUID(project_id)},
    )
    row = result.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Project not found")

    org_id = str(row[0])

    # Get org plan
    plan_result = await session.execute(
        text("SELECT plan FROM organizations WHERE id = :oid"),
        {"oid": uuid.UUID(org_id)},
    )
    plan_row = plan_result.fetchone()
    plan = plan_row[0].lower() if plan_row else "starter"

    # Get usage cost from billing_events
    cost_result = await session.execute(
        text(
            "SELECT COALESCE(SUM(amount), 0) FROM billing_events "
            "WHERE project_id = :pid"
        ),
        {"pid": uuid.UUID(project_id)},
    )
    usage_cost = float(cost_result.scalar()) or 0.0

    # Subscription cost by plan
    from core.billing import TIER_COSTS

    subscription_cost = TIER_COSTS.get(plan, 0.0)

    return CostResponse(
        project_id=project_id,
        subscription_cost=subscription_cost,
        usage_cost=usage_cost,
        total_cost=subscription_cost + usage_cost,
        plan=plan,
        breakdown={
            "monthly_subscription": subscription_cost,
            "build_usage": usage_cost,
        },
    )


@router.get("/{project_id}/audit-log", response_model=List[AuditLogEntry])
async def get_audit_log(
    project_id: str,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
    limit: int = Query(50, ge=1, le=200),
) -> List[AuditLogEntry]:
    """Get the audit trail for a project."""
    user_id = user["user_id"]
    await verify_project_access(session, user_id, project_id, minimum_role="viewer")

    result = await session.execute(
        text(
            "SELECT id, user_id, action, resource_type, resource_id, details, created_at "
            "FROM audit_logs "
            "WHERE resource_type = 'project' AND resource_id = :pid "
            "ORDER BY created_at DESC LIMIT :limit"
        ),
        {"pid": uuid.UUID(project_id), "limit": limit},
    )

    return [
        AuditLogEntry(
            id=str(row[0]),
            user_id=str(row[1]) if row[1] else None,
            action=row[2],
            resource_type=row[3],
            resource_id=str(row[4]) if row[4] else None,
            details=row[5],
            created_at=str(row[6]),
        )
        for row in result.fetchall()
    ]
