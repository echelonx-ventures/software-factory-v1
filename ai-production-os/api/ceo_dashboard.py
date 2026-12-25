"""
CEO Dashboard API for AI Production OS.

Provides REST endpoints for the CEO dashboard.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from core.database import get_db_session
from core.health import get_health_response
from core.ceo_dashboard import (
    get_overview,
    get_revenue_metrics,
    get_build_trends,
    get_model_utilization,
    get_error_summary,
)

router = APIRouter(prefix="/dashboard", tags=["ceo-dashboard"])


# ---------------------------------------------------------------------------
# GET /dashboard/overview
# ---------------------------------------------------------------------------

@router.get("/overview")
async def dashboard_overview(
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """Get key operational metrics."""
    return await get_overview(session)


# ---------------------------------------------------------------------------
# GET /dashboard/revenue
# ---------------------------------------------------------------------------

@router.get("/revenue")
async def dashboard_revenue(
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """Get revenue metrics (MRR, ARR, churn, etc.)."""
    return await get_revenue_metrics(session)


# ---------------------------------------------------------------------------
# GET /dashboard/builds
# ---------------------------------------------------------------------------

@router.get("/builds")
async def dashboard_builds(
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """Get build trends for the last 30 days."""
    return await get_build_trends(session)


# ---------------------------------------------------------------------------
# GET /dashboard/models
# ---------------------------------------------------------------------------

@router.get("/models")
async def dashboard_models(
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """Get model utilization statistics."""
    return await get_model_utilization(session)


# ---------------------------------------------------------------------------
# GET /dashboard/errors
# ---------------------------------------------------------------------------

@router.get("/errors")
async def dashboard_errors(
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """Get error summary and trends."""
    return await get_error_summary(session)


# ---------------------------------------------------------------------------
# GET /dashboard/health
# ---------------------------------------------------------------------------

@router.get("/health")
async def dashboard_health():
    """Health check for the dashboard service."""
    return get_health_response()
