"""
Dashboard API v1 for AI Production OS.

Org overview, recent builds, cost breakdown, quota usage, and system metrics.

Routes:
- GET /api/v1/dashboard/overview - org overview (builds this month, cost, success rate)
- GET /api/v1/dashboard/builds   - recent builds (last 30)
- GET /api/v1/dashboard/cost     - cost breakdown by model, by project
- GET /api/v1/dashboard/quota    - current quota usage
- GET /api/v1/dashboard/metrics  - system metrics (queue depth, worker count, error rate)
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from core.database import get_db_session
from core.billing import get_monthly_usage
from core.config_store import get_plan
from core.rbac import get_default_org_id, verify_org_access, require_platform_admin

logger = structlog.get_logger("dashboard_api_v1")

router = APIRouter(prefix="/dashboard", tags=["v1-dashboard"])

REDIS_HOST = os.getenv("REDIS_HOST", "redis")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))


# ---------------------------------------------------------------------------
# Response models
# ---------------------------------------------------------------------------


class OverviewResponse(BaseModel):
    """Organization overview metrics."""

    org_id: str
    org_name: str
    plan: str
    builds_this_month: int
    tokens_used: int
    api_calls_this_month: int
    total_cost: float
    success_rate: float
    active_projects: int
    total_projects: int

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "org_id": "00000000-0000-0000-0000-000000000001",
                    "org_name": "Acme Corp",
                    "plan": "growth",
                    "builds_this_month": 12,
                    "tokens_used": 45000,
                    "api_calls_this_month": 3200,
                    "total_cost": 1050.0,
                    "success_rate": 92.5,
                    "active_projects": 5,
                    "total_projects": 8,
                }
            ]
        }
    }


class BuildEntry(BaseModel):
    """Single build entry."""

    project_id: str
    project_name: str
    status: str
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    duration_ms: Optional[int] = None
    cost: float = 0.0


class CostBreakdown(BaseModel):
    """Cost breakdown by project and model."""

    org_id: str
    plan: str
    subscription_cost: float
    total_usage_cost: float
    total_cost: float
    by_project: List[Dict[str, Any]] = []
    by_model: List[Dict[str, Any]] = []


class QuotaResponse(BaseModel):
    """Quota usage response."""

    org_id: str
    plan: str
    builds: Dict[str, Any] = {}
    tokens: Dict[str, Any] = {}
    api_requests: Dict[str, Any] = {}


class SystemMetrics(BaseModel):
    """System-level metrics."""

    queue_depth: int = 0
    worker_count: int = 0
    error_rate_1h: float = 0.0
    error_rate_24h: float = 0.0
    total_projects: int = 0
    active_builds: int = 0
    avg_build_duration_ms: float = 0.0


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.get("/overview", response_model=OverviewResponse)
async def dashboard_overview_v1(
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
    org_id: Optional[str] = Query(None, description="Defaults to the caller's own organization"),
) -> OverviewResponse:
    """
    Get org overview: builds this month, cost, success rate.

    Returns high-level metrics for the organization including build count,
    token usage, API calls, total cost, and project statistics.
    """
    user_id = user["user_id"]
    if org_id is None:
        org_id = await get_default_org_id(session, user_id)
        if org_id is None:
            raise HTTPException(status_code=403, detail="You do not belong to an organization")
    await verify_org_access(session, user_id, org_id, minimum_role="viewer")

    usage = await get_monthly_usage(session, org_id)

    plan = usage["plan"]
    subscription = get_plan(plan).price_monthly
    total_cost = subscription + usage.get("cost_usd", 0.0)

    projects_result = await session.execute(
        text(
            "SELECT COUNT(*), COUNT(CASE WHEN status IN ('queued', 'building') THEN 1 END) "
            "FROM projects WHERE org_id = :oid AND status <> 'deleted'"
        ),
        {"oid": UUID(org_id)},
    )
    proj_row = projects_result.fetchone()
    total_projects = proj_row[0] if proj_row else 0
    active_projects = proj_row[1] if proj_row else 0

    runs_result = await session.execute(
        text(
            "SELECT COUNT(CASE WHEN status IN ('done', 'failed') THEN 1 END), "
            "COUNT(CASE WHEN status = 'done' THEN 1 END) "
            "FROM projects WHERE org_id = :oid"
        ),
        {"oid": UUID(org_id)},
    )
    runs_row = runs_result.fetchone()
    total_runs = runs_row[0] if runs_row else 0
    successful_runs = runs_row[1] if runs_row else 0
    success_rate = (successful_runs / total_runs * 100) if total_runs > 0 else 0.0

    name_result = await session.execute(
        text("SELECT name FROM organizations WHERE id = :oid"),
        {"oid": UUID(org_id)},
    )
    name_row = name_result.fetchone()
    org_name = name_row[0] if name_row else "Unknown"

    return OverviewResponse(
        org_id=org_id,
        org_name=org_name,
        plan=plan,
        builds_this_month=usage.get("builds", 0),
        tokens_used=usage.get("tokens", 0),
        api_calls_this_month=usage.get("api_requests", 0),
        total_cost=total_cost,
        success_rate=round(success_rate, 1),
        active_projects=active_projects,
        total_projects=total_projects,
    )


@router.get("/builds", response_model=List[BuildEntry])
async def dashboard_builds_v1(
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
    org_id: str = Query(..., description="Organization ID"),
    limit: int = Query(30, ge=1, le=100, description="Max results"),
) -> List[BuildEntry]:
    """
    Get recent builds for the organization.

    Returns the most recent builds (default: last 30), including project
    details, status, duration, and estimated cost.
    """
    user_id = user["user_id"]
    await verify_org_access(session, user_id, org_id, minimum_role="viewer")

    result = await session.execute(
        text(
            "SELECT p.id, p.name, p.status, ar.created_at, ar.finished_at, ar.runtime_ms, ar.cost_estimate "
            "FROM agent_runs ar "
            "JOIN projects p ON p.id = ar.project_id "
            "WHERE p.org_id = :oid "
            "ORDER BY ar.created_at DESC "
            "LIMIT :limit"
        ),
        {"oid": UUID(org_id), "limit": limit},
    )

    return [
        BuildEntry(
            project_id=str(row[0]),
            project_name=row[1],
            status=row[2],
            started_at=str(row[3]) if row[3] else None,
            finished_at=str(row[4]) if row[4] else None,
            duration_ms=int(row[5]) if row[5] else None,
            cost=float(row[6]) if row[6] else 0.0,
        )
        for row in result.fetchall()
    ]


@router.get("/cost", response_model=CostBreakdown)
async def dashboard_cost_v1(
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
    org_id: str = Query(..., description="Organization ID"),
) -> CostBreakdown:
    """
    Get cost breakdown by project and by model.

    Returns subscription cost, usage cost, and per-project/per-model
    breakdowns for the organization.
    """
    user_id = user["user_id"]
    await verify_org_access(session, user_id, org_id, minimum_role="viewer")

    plan_result = await session.execute(
        text("SELECT plan FROM organizations WHERE id = :oid"),
        {"oid": UUID(org_id)},
    )
    plan_row = plan_result.fetchone()
    plan = plan_row[0].lower() if plan_row else get_plan(None).code
    subscription = get_plan(plan).price_monthly

    by_project_result = await session.execute(
        text(
            "SELECT p.id, p.name, COALESCE(SUM(be.amount), 0) "
            "FROM billing_events be "
            "JOIN projects p ON p.id = be.project_id "
            "WHERE be.org_id = :oid AND be.project_id IS NOT NULL "
            "GROUP BY p.id, p.name "
            "ORDER BY SUM(be.amount) DESC"
        ),
        {"oid": UUID(org_id)},
    )

    by_project = [
        {"project_id": str(row[0]), "project_name": row[1], "cost": float(row[2])}
        for row in by_project_result.fetchall()
    ]

    by_model_result = await session.execute(
        text(
            "SELECT ar.model_name, COUNT(*), COALESCE(SUM(ar.cost_estimate), 0) "
            "FROM agent_runs ar "
            "JOIN projects p ON p.id = ar.project_id "
            "WHERE p.org_id = :oid "
            "GROUP BY ar.model_name "
            "ORDER BY SUM(ar.cost_estimate) DESC"
        ),
        {"oid": UUID(org_id)},
    )

    by_model = [
        {
            "model": row[0],
            "inference_count": int(row[1]),
            "estimated_cost": float(row[2]),
        }
        for row in by_model_result.fetchall()
    ]

    total_usage = sum(p["cost"] for p in by_project)

    return CostBreakdown(
        org_id=org_id,
        plan=plan,
        subscription_cost=subscription,
        total_usage_cost=total_usage,
        total_cost=subscription + total_usage,
        by_project=by_project,
        by_model=by_model,
    )


@router.get("/quota", response_model=QuotaResponse)
async def dashboard_quota_v1(
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
    org_id: str = Query(..., description="Organization ID"),
) -> QuotaResponse:
    """
    Get current quota usage for the organization.

    Shows used vs. limit for builds, tokens, and API requests based on
    the organization's plan tier.
    """
    user_id = user["user_id"]
    await verify_org_access(session, user_id, org_id, minimum_role="viewer")

    plan_result = await session.execute(
        text("SELECT plan FROM organizations WHERE id = :oid"),
        {"oid": UUID(org_id)},
    )
    plan_row = plan_result.fetchone()
    plan = plan_row[0].lower() if plan_row else get_plan(None).code

    tier = get_plan(plan).quotas

    billing_module = __import__("core.billing", fromlist=["check_quota"])

    builds_check = await billing_module.check_quota(session, org_id, resource="builds")
    tokens_check = await billing_module.check_quota(session, org_id, resource="tokens")
    api_check = await billing_module.check_quota(session, org_id, resource="api_requests")

    return QuotaResponse(
        org_id=org_id,
        plan=plan,
        builds={
            "used": builds_check["used"],
            "limit": builds_check["limit"],
            "remaining": (builds_check["limit"] - builds_check["used"]) if builds_check["limit"] else None,
            "allowed": builds_check["allowed"],
        },
        tokens={
            "used": tokens_check["used"],
            "limit": tokens_check["limit"],
            "remaining": (tokens_check["limit"] - tokens_check["used"]) if tokens_check["limit"] else None,
            "allowed": tokens_check["allowed"],
        },
        api_requests={
            "used": api_check["used"],
            "limit": api_check["limit"],
            "remaining": (api_check["limit"] - api_check["used"]) if api_check["limit"] else None,
            "allowed": api_check["allowed"],
        },
    )


@router.get("/metrics", response_model=SystemMetrics)
async def dashboard_metrics_v1(
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(require_platform_admin),
) -> SystemMetrics:
    """
    Get system-level metrics.

    Returns queue depth, worker count, error rates, and aggregate
    build statistics across the system.
    """

    queue_depth = 0
    worker_count = 0

    try:
        import redis as redis_lib

        r = redis_lib.Redis(
            host=REDIS_HOST,
            port=REDIS_PORT,
            decode_responses=True,
            connect_timeout=2,
        )
        queue_depth = r.llen("jobs")
        worker_count = r.scard("workers")
    except Exception:
        pass

    stats_result = await session.execute(
        text(
            "SELECT "
            "COUNT(*) as total, "
            "COUNT(CASE WHEN status = 'building' THEN 1 END) as active_builds, "
            "AVG(CASE WHEN runtime_ms > 0 THEN runtime_ms END) as avg_duration "
            "FROM projects"
        )
    )
    stats_row = stats_result.fetchone()
    total_projects = stats_row[0] if stats_row else 0
    active_builds = stats_row[1] if stats_row else 0
    avg_duration = float(stats_row[2]) if stats_row and stats_row[2] else 0.0

    error_1h_result = await session.execute(
        text(
            "SELECT COUNT(*) FROM billing_events "
            "WHERE created_at >= NOW() - INTERVAL '1 hour' "
            "AND meta->>'status_code' IN ('500', '502', '503', '504')"
        )
    )
    error_1h = int(error_1h_result.scalar()) or 0

    total_1h_result = await session.execute(
        text("SELECT COUNT(*) FROM billing_events WHERE created_at >= NOW() - INTERVAL '1 hour'")
    )
    total_1h = int(total_1h_result.scalar()) or 1

    error_24h_result = await session.execute(
        text(
            "SELECT COUNT(*) FROM billing_events "
            "WHERE created_at >= NOW() - INTERVAL '24 hours' "
            "AND meta->>'status_code' IN ('500', '502', '503', '504')"
        )
    )
    error_24h = int(error_24h_result.scalar()) or 0

    total_24h_result = await session.execute(
        text("SELECT COUNT(*) FROM billing_events WHERE created_at >= NOW() - INTERVAL '24 hours'")
    )
    total_24h = int(total_24h_result.scalar()) or 1

    error_rate_1h = (error_1h / total_1h * 100) if total_1h > 0 else 0.0
    error_rate_24h = (error_24h / total_24h * 100) if total_24h > 0 else 0.0

    return SystemMetrics(
        queue_depth=queue_depth,
        worker_count=worker_count,
        error_rate_1h=round(error_rate_1h, 2),
        error_rate_24h=round(error_rate_24h, 2),
        total_projects=total_projects,
        active_builds=active_builds,
        avg_build_duration_ms=round(avg_duration, 1),
    )
