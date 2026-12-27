"""
Billing API v1 for AI Production OS.

Provides REST endpoints for billing management: usage tracking, invoices,
plan management, and payment history.

Routes:
- GET /api/v1/billing/usage       - current month usage summary
- GET /api/v1/billing/plan        - current subscription plan
- POST /api/v1/billing/plan       - change subscription plan
"""

from __future__ import annotations

import uuid
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from core.database import get_db_session
from core.rbac import require_platform_admin, verify_org_access
from core import invoicing, subscriptions
from core.billing import get_monthly_usage
from core.config_store import get_plan, plans
from platform_config.tax import clean_details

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


class CheckoutRequest(BaseModel):
    """What to buy and how to pay."""

    org_id: str
    plan: str
    provider_id: str


class BillingDetails(BaseModel):
    """Who invoices are addressed to."""

    name: str
    address: str
    country: str
    region: str = ""
    tax_number: str = ""


class PlanResponse(BaseModel):
    """Current subscription plan."""

    plan: str
    monthly_cost: float
    quota: Dict[str, Any]


class ChangePlanRequest(BaseModel):
    """Request body for changing plan."""

    plan: str = Field(..., description="Code of the new plan")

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
        plan=usage["plan"],
        builds=usage.get("builds", 0),
        tokens=usage.get("tokens", 0),
        api_requests=usage.get("api_requests", 0),
        cost_usd=usage.get("cost_usd", 0.0),
    )


async def _own_subscription(session: AsyncSession, user: dict, subscription_id: uuid.UUID):
    sub = await subscriptions.get(session, subscription_id)
    await verify_org_access(session, user["user_id"], str(sub.org_id), minimum_role="admin")
    return sub


@router.get("/subscription")
async def billing_subscription_v1(
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
    org_id: str = Query(..., description="Organization ID"),
) -> Dict[str, Any]:
    """The organization's subscription, open checkout, payments, and ways to pay."""
    await verify_org_access(session, user["user_id"], org_id, minimum_role="admin")
    return await subscriptions.view(session, org_id)


@router.put("/details")
async def billing_details_v1(
    req: BillingDetails,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
    org_id: str = Query(..., description="Organization ID"),
) -> Dict[str, Any]:
    """Save the name, address and tax number for invoices, which also decide the tax."""
    await verify_org_access(session, user["user_id"], org_id, minimum_role="admin")
    await invoicing.save_details(session, uuid.UUID(org_id), clean_details(**req.model_dump()))
    return await subscriptions.view(session, org_id)


@router.get("/invoices/{invoice_id}")
async def billing_invoice_v1(
    invoice_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> Dict[str, Any]:
    invoice = await invoicing.get_invoice(session, invoice_id)
    await verify_org_access(session, user["user_id"], str(invoice.org_id), minimum_role="admin")
    return invoicing.show(invoice)


@router.post("/checkout")
async def billing_checkout_v1(
    req: CheckoutRequest,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> Dict[str, Any]:
    """Start paying for a plan."""
    await verify_org_access(session, user["user_id"], req.org_id, minimum_role="admin")
    await subscriptions.start(session, user["user_id"], req.org_id, req.plan, req.provider_id)
    return await subscriptions.view(session, req.org_id)


@router.post("/subscriptions/{subscription_id}/refresh")
async def billing_refresh_v1(
    subscription_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> Dict[str, Any]:
    """Ask the payment provider for news, for example after returning from its page."""
    sub = await _own_subscription(session, user, subscription_id)
    await subscriptions.refresh(session, sub)
    return await subscriptions.view(session, str(sub.org_id))


@router.post("/subscriptions/{subscription_id}/cancel")
async def billing_cancel_v1(
    subscription_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> Dict[str, Any]:
    """Stop at the end of the paid month, or at once if nothing was paid."""
    sub = await _own_subscription(session, user, subscription_id)
    await subscriptions.cancel(session, sub)
    return await subscriptions.view(session, str(sub.org_id))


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
    plan = plan_row[0].lower() if plan_row else get_plan(None).code

    return PlanResponse(
        plan=plan,
        monthly_cost=get_plan(plan).price_monthly,
        quota=get_plan(plan).quotas,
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

    Customers get a plan by paying for it, see ``core/subscriptions.py``.
    """
    if req.plan not in [p.code for p in plans()]:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid plan '{req.plan}'. Must be one of: {', '.join(p.code for p in plans())}",
        )

    await session.execute(
        text("UPDATE organizations SET plan = :plan WHERE id = :oid"),
        {"plan": req.plan, "oid": org_id},
    )
    await session.commit()

    return {
        "ok": True,
        "plan": req.plan,
        "monthly_cost": get_plan(req.plan).price_monthly,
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
    current_plan = plan_row[0].lower() if plan_row else get_plan(None).code

    return [
        AvailablePlan(
            plan=p.code,
            monthly_cost=p.price_monthly,
            quota=p.quotas,
            is_current=(p.code == current_plan),
        )
        for p in plans() if p.is_public or p.code == current_plan
    ]
