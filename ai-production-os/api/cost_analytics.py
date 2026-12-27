"""
Cost Analytics API for AI Production OS.

Provides REST endpoints for cost tracking and analysis.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from core.database import get_db_session
from core.cost_analytics import (
    get_build_cost,
    get_project_cost_trend,
    get_org_monthly_cost,
    get_cost_by_module,
    get_cost_by_model,
    estimate_project_cost,
)

router = APIRouter(prefix="/cost", tags=["cost-analytics"])


class EstimateRequest(BaseModel):
    prompt: str = Field(..., max_length=10000)


# ---------------------------------------------------------------------------
# GET /cost/projects/{id}
# ---------------------------------------------------------------------------

@router.get("/projects/{project_id}")
async def api_build_cost(
    project_id: str,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """Get total build cost for a project."""
    return await get_build_cost(project_id, session)


# ---------------------------------------------------------------------------
# GET /cost/projects/{id}/trend
# ---------------------------------------------------------------------------

@router.get("/projects/{project_id}/trend")
async def api_project_cost_trend(
    project_id: str,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """Get cost trend for a project over time."""
    return await get_project_cost_trend(project_id, session)


# ---------------------------------------------------------------------------
# GET /cost/orgs/{id}/monthly
# ---------------------------------------------------------------------------

@router.get("/orgs/{org_id}/monthly")
async def api_org_monthly_cost(
    org_id: str,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """Get total monthly cost for an organization."""
    return await get_org_monthly_cost(org_id, session)


# ---------------------------------------------------------------------------
# GET /cost/modules
# ---------------------------------------------------------------------------

@router.get("/modules")
async def api_cost_by_module(
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """Get cost breakdown by module across all projects."""
    return await get_cost_by_module(session, user["user_id"])


# ---------------------------------------------------------------------------
# GET /cost/models
# ---------------------------------------------------------------------------

@router.get("/models")
async def api_cost_by_model(
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """Get cost breakdown by model across all projects."""
    return await get_cost_by_model(session, user["user_id"])


# ---------------------------------------------------------------------------
# POST /cost/estimate
# ---------------------------------------------------------------------------

@router.post("/estimate")
async def api_estimate_cost(
    req: EstimateRequest,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """Estimate project cost before build."""
    return await estimate_project_cost(req.prompt, session)
