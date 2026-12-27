"""
Billing API v1 for AI Production OS.

Provides REST endpoints for billing management: usage tracking, invoices,
plan management, and payment history.

Routes:
- GET /api/v1/billing/usage       - current month usage summary
- GET /api/v1/billing/invoices    - list invoices
- GET /api/v1/billing/invoices/{id} - get invoice details
- GET /api/v1/billing/payments    - list payment history
- GET /api/v1/billing/plan        - current subscription plan
- POST /api/v1/billing/plan       - change subscription plan
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from core.database import get_db_session
from core.rbac import require_platform_admin, verify_org_access
from core.billing import get_monthly_usage, get_monthly_cost, TIER_COSTS, TIER_QUOTAS

router = APIRouter(prefix="/billing", tags=["v1-billing"])


# ---------------------------------------------------------------------------
# Request/Response models
# ---------------------------------------------------------------------------


class UsageSummaryResponse(BaseModel):
    """Monthly usage summary."""

    org_id: str
    plan: str
    builds: int = Field(..., description="Number of builds this month")
    tokens: int = Field(..., description="Tokens consumed this month")
    api_requests: int = Field(..., description="API calls this month")
    cost_usd: float = Field(..., description="Total cost in USD")

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "org_id": "00000000-0000-0000-0000-000000000001",
                    "plan": "growth",
                    "builds": 12,
                    "tokens": 45000,
                    "api_requests": 3200,
                    "cost_usd": 1050.0,
                }
            ]
        }
    }


class InvoiceEntry(BaseModel):
    """Single invoice entry."""

    id: str
    amount: float
    currency: str
    period_start: str
    period_end: str
    status: str
    invoice_url: Optional[str] = None
    created_at: str


class PaymentEntry(BaseModel):
    """Single payment entry."""

    id: str
    amount: float
    currency: str
    method: str
    status: str
    created_at: str


class PlanResponse(BaseModel):
    """Current subscription plan."""

    plan: str
    monthly_cost: float
    quota: Dict[str, Any]


class ChangePlanRequest(BaseModel):
    """Request body for changing plan."""

    plan: str = Field(..., description="New plan: starter, growth, pro, enterprise")

    model_config = {
        "json_schema_extra": {
            "examples": [
                {"plan": "pro"}
            ]
        }
    }


class AvailablePlan(BaseModel):
    """An available subscription plan."""

    plan: str
    monthly_cost: float
    quota: Dict[str, Any]
    is_current: bool = False


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.get("/usage", response_model=UsageSummaryResponse)
async def billing_usage_v1(
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
    org_id: str = Query(..., description="Organization ID"),
) -> UsageSummaryResponse:
    """
    Get current month usage summary for the organization.

    Returns builds, tokens, API requests, and total cost
    for the current billing period.
    """
    await verify_org_access(session, user["user_id"], org_id, minimum_role="viewer")
    usage = await get_monthly_usage(session, org_id)
    return UsageSummaryResponse(
        org_id=org_id,
        plan=usage.get("plan", "starter"),
        builds=usage.get("builds", 0),
        tokens=usage.get("tokens", 0),
        api_requests=usage.get("api_requests", 0),
        cost_usd=usage.get("cost_usd", 0.0),
    )


@router.get("/invoices", response_model=List[InvoiceEntry])
async def billing_invoices_v1(
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
    org_id: str = Query(..., description="Organization ID"),
    limit: int = Query(20, ge=1, le=100),
) -> List[InvoiceEntry]:
    """
    List invoices for the organization.

    Returns recent invoices with amounts, periods, and status.
    """
    await verify_org_access(session, user["user_id"], org_id, minimum_role="admin")
    result = await session.execute(
        text(
            "SELECT id, amount, currency, period_start, period_end, status, invoice_url, created_at "
            "FROM invoices WHERE org_id = :oid ORDER BY created_at DESC LIMIT :limit"
        ),
        {"oid": org_id, "limit": limit},
    )
    rows = result.fetchall()
    return [
        InvoiceEntry(
            id=str(row[0]),
            amount=float(row[1]) if row[1] else 0.0,
            currency=row[2] or "USD",
            period_start=str(row[3]) if row[3] else "",
            period_end=str(row[4]) if row[4] else "",
            status=row[5] or "pending",
            invoice_url=row[6],
            created_at=str(row[7]) if row[7] else "",
        )
        for row in rows
    ]


@router.get("/invoices/{invoice_id}")
async def billing_invoice_detail_v1(
    invoice_id: str,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
    org_id: str = Query(..., description="Organization ID"),
):
    """
    Get detailed invoice information.

    Returns the full invoice including line items and payment status.
    """
    await verify_org_access(session, user["user_id"], org_id, minimum_role="admin")
    result = await session.execute(
        text(
            "SELECT id, amount, currency, period_start, period_end, status, invoice_url, created_at "
            "FROM invoices WHERE id = :iid AND org_id = :oid"
        ),
        {"iid": invoice_id, "oid": org_id},
    )
    row = result.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Invoice not found")

    # Get line items
    items_result = await session.execute(
        text(
            "SELECT description, amount, currency, created_at "
            "FROM invoice_items WHERE invoice_id = :iid ORDER BY created_at"
        ),
        {"iid": invoice_id},
    )
    items = [
        {"description": r[0], "amount": float(r[1]), "currency": r[2], "created_at": str(r[3])}
        for r in items_result.fetchall()
    ]

    return {
        "id": str(row[0]),
        "amount": float(row[1]) if row[1] else 0.0,
        "currency": row[2] or "USD",
        "period_start": str(row[3]) if row[3] else "",
        "period_end": str(row[4]) if row[4] else "",
        "status": row[5] or "pending",
        "invoice_url": row[6],
        "created_at": str(row[7]) if row[7] else "",
        "items": items,
    }


@router.get("/payments", response_model=List[PaymentEntry])
async def billing_payments_v1(
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
    org_id: str = Query(..., description="Organization ID"),
    limit: int = Query(20, ge=1, le=100),
) -> List[PaymentEntry]:
    """
    List payment history for the organization.

    Returns recent payments with amounts, methods, and status.
    """
    await verify_org_access(session, user["user_id"], org_id, minimum_role="admin")
    result = await session.execute(
        text(
            "SELECT id, amount, currency, payment_method, status, created_at "
            "FROM payments WHERE org_id = :oid ORDER BY created_at DESC LIMIT :limit"
        ),
        {"oid": org_id, "limit": limit},
    )
    rows = result.fetchall()
    return [
        PaymentEntry(
            id=str(row[0]),
            amount=float(row[1]) if row[1] else 0.0,
            currency=row[2] or "USD",
            method=row[3] or "unknown",
            status=row[4] or "unknown",
            created_at=str(row[5]) if row[5] else "",
        )
        for row in rows
    ]


@router.get("/plan", response_model=PlanResponse)
async def billing_plan_v1(
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
    org_id: str = Query(..., description="Organization ID"),
) -> PlanResponse:
    """
    Get the current subscription plan for the organization.

    Returns the plan name, monthly cost, and current quota limits.
    """
    await verify_org_access(session, user["user_id"], org_id, minimum_role="viewer")
    plan_result = await session.execute(
        text("SELECT plan FROM organizations WHERE id = :oid"),
        {"oid": org_id},
    )
    plan_row = plan_result.fetchone()
    plan = plan_row[0].lower() if plan_row else "starter"

    return PlanResponse(
        plan=plan,
        monthly_cost=TIER_COSTS.get(plan, 0.0),
        quota=TIER_QUOTAS.get(plan, TIER_QUOTAS["starter"]),
    )


@router.post("/plan")
async def billing_change_plan_v1(
    req: ChangePlanRequest,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(require_platform_admin),
    org_id: str = Query(..., description="Organization ID"),
):
    """
    Change an organization's subscription plan. Platform admins only.

    Customers cannot change plans themselves until payments exist: a plan must
    not be granted without being paid for.

    Available plans: starter ($199/mo), growth ($999/mo), pro ($2999/mo), enterprise ($10000/mo).
    """
    valid_plans = list(TIER_COSTS.keys())
    if req.plan not in valid_plans:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid plan '{req.plan}'. Must be one of: {', '.join(valid_plans)}",
        )

    await session.execute(
        text("UPDATE organizations SET plan = :plan WHERE id = :oid"),
        {"plan": req.plan, "oid": org_id},
    )
    await session.commit()

    return {
        "ok": True,
        "plan": req.plan,
        "monthly_cost": TIER_COSTS[req.plan],
        "message": f"Plan updated to {req.plan}",
    }


@router.get("/plans", response_model=List[AvailablePlan])
async def billing_available_plans_v1(
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
    org_id: str = Query(..., description="Organization ID"),
) -> List[AvailablePlan]:
    """
    List all available subscription plans.

    Returns all available plans with their costs and quotas,
    marking the current plan.
    """
    await verify_org_access(session, user["user_id"], org_id, minimum_role="viewer")
    plan_result = await session.execute(
        text("SELECT plan FROM organizations WHERE id = :oid"),
        {"oid": org_id},
    )
    plan_row = plan_result.fetchone()
    current_plan = plan_row[0].lower() if plan_row else "starter"

    return [
        AvailablePlan(
            plan=plan,
            monthly_cost=cost,
            quota=TIER_QUOTAS.get(plan, {}),
            is_current=(plan == current_plan),
        )
        for plan, cost in TIER_COSTS.items()
    ]
