"""
Cost Analytics API v1 for AI Production OS.

Provides REST endpoints for cost tracking and analysis.

Routes:
- GET  /api/v1/cost/projects/{id}    - get build cost for a project
- GET  /api/v1/cost/projects/{id}/trend - cost trend over time
- GET  /api/v1/cost/orgs/{id}/monthly  - total monthly cost for an org
- GET  /api/v1/cost/modules            - cost breakdown by module
- GET  /api/v1/cost/models             - cost breakdown by model
- POST /api/v1/cost/estimate           - estimate project cost before build
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from core.database import get_db_session
from core.rbac import verify_org_access, verify_project_access
from core.cost_analytics import (
    get_build_cost,
    get_project_cost_trend,
    get_org_monthly_cost,
    get_cost_by_module,
    get_cost_by_model,
    estimate_project_cost,
)

router = APIRouter(prefix="/cost", tags=["v1-cost"])


# ---------------------------------------------------------------------------
# Request/Response models
# ---------------------------------------------------------------------------


class EstimateRequest(BaseModel):
    """Request body for cost estimation."""

    prompt: str = Field(..., max_length=10000, description="Project description for cost estimation")

    model_config = {
        "json_schema_extra": {
            "examples": [
                {"prompt": "Build a SaaS CRM with billing, dashboard, and email notifications"}
            ]
        }
    }


class ProjectCostResponse(BaseModel):
    """Project build cost response."""

    project_id: str = Field(..., description="Project UUID")
    total_cost: float = Field(..., description="Total build cost in USD")
    currency: str = Field("USD", description="Currency code")
    by_module: list = Field(default_factory=list, description="Cost breakdown by module")


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.get("/projects/{project_id}")
async def api_build_cost_v1(
    project_id: str,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """
    Get total build cost for a project.

    Returns the total cost incurred for building a specific project,
    including a breakdown by module.
    """
    await verify_project_access(session, user["user_id"], project_id, minimum_role="viewer")
    return await get_build_cost(project_id, session)


@router.get("/projects/{project_id}/trend")
async def api_project_cost_trend_v1(
    project_id: str,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """
    Get cost trend for a project over time.

    Returns a time series of costs incurred for a project,
    useful for understanding cost accumulation during the build process.
    """
    await verify_project_access(session, user["user_id"], project_id, minimum_role="viewer")
    return await get_project_cost_trend(project_id, session)


@router.get("/orgs/{org_id}/monthly")
async def api_org_monthly_cost_v1(
    org_id: str,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """
    Get total monthly cost for an organization.

    Returns the organization's total cost for the current billing
    month, including subscription and usage costs.
    """
    await verify_org_access(session, user["user_id"], org_id, minimum_role="viewer")
    return await get_org_monthly_cost(org_id, session)


@router.get("/modules")
async def api_cost_by_module_v1(
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """
    Get cost breakdown by module across the caller's projects.

    Returns the total cost attributed to each build module
    (planning, frontend, backend, database, qa, etc.)
    """
    return await get_cost_by_module(session, user["user_id"])


@router.get("/models")
async def api_cost_by_model_v1(
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """
    Get cost breakdown by model across the caller's projects.

    Returns the total cost attributed to each AI model used
    during the build process.
    """
    return await get_cost_by_model(session, user["user_id"])


@router.post("/estimate")
async def api_estimate_cost_v1(
    req: EstimateRequest,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """
    Estimate project cost before build.

    Analyzes the project description prompt and provides a cost
    estimate based on the expected modules, complexity, and model usage.
    """
    return await estimate_project_cost(req.prompt, session)
