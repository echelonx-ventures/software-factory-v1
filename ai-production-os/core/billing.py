"""
Billing & Metering System for AI Production OS.

Tracks usage-based metering (builds, tokens, API requests) per organization
and enforces pricing-tier quotas. Writes events to the billing_events table.

All pricing tiers are loaded from billing/pricing.json.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Dict, Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# ---------------------------------------------------------------------------
# Pricing configuration
# ---------------------------------------------------------------------------

_PRICING_FILE = Path(__file__).resolve().parent.parent / "billing" / "pricing.json"

# Default pricing tiers (matches billing/pricing.json)
DEFAULT_PRICING: Dict[str, int] = {
    "starter": 199,
    "growth": 999,
    "pro": 2999,
    "enterprise": 10000,
}

# Default quota definitions per tier (monthly limits, used as fallback)
# Builds per month | Token budget (thousands) | API requests (millions)
DEFAULT_QUOTAS: Dict[str, Dict[str, Optional[int]]] = {
    "starter":  {"builds": 10,    "tokens_k": 100,   "api_requests": 1_000_000},
    "growth":   {"builds": 50,    "tokens_k": 500,   "api_requests": 5_000_000},
    "pro":      {"builds": 200,   "tokens_k": 2000,  "api_requests": 20_000_000},
    "enterprise": {"builds": None, "tokens_k": None, "api_requests": None},  # unlimited
}


def load_pricing() -> tuple[Dict[str, int], Dict[str, Dict[str, Optional[int]]]]:
    """
    Load pricing from billing/pricing.json, falling back to defaults.

    Supports two formats:
    1. New nested format: {"tiers": {"starter": {"monthly_cost": 199, "quotas": {...}}}}
    2. Legacy flat format: {"starter": 199, "growth": 999, ...}

    Returns
    -------
    tuple[dict, dict]
        (pricing_costs, tier_quotas)
    """
    try:
        with open(_PRICING_FILE, "r") as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return DEFAULT_PRICING.copy(), {k: v.copy() for k, v in DEFAULT_QUOTAS.items()}

    costs: Dict[str, int] = {}
    quotas: Dict[str, Dict[str, Optional[int]]] = {}

    if "tiers" in data:
        # New nested format
        for tier_key, tier_data in data["tiers"].items():
            key = tier_key.lower()
            costs[key] = int(tier_data.get("monthly_cost", DEFAULT_PRICING.get(key, 0)))
            tier_quotas_raw = tier_data.get("quotas", {})
            quotas[key] = {
                "builds": tier_quotas_raw.get("builds"),
                "tokens_k": tier_quotas_raw.get("tokens_k"),
                "api_requests": tier_quotas_raw.get("api_requests"),
            }
    else:
        # Legacy flat format: {"starter": 199, ...}
        costs = {k.lower(): int(v) for k, v in data.items()}
        quotas = {k: v.copy() for k, v in DEFAULT_QUOTAS.items()}

    # Fill in missing tiers from defaults
    for key in DEFAULT_PRICING:
        if key not in costs:
            costs[key] = DEFAULT_PRICING[key]
        if key not in quotas:
            quotas[key] = DEFAULT_QUOTAS.get(key, {"builds": None, "tokens_k": None, "api_requests": None}).copy()

    return costs, quotas


_LOADED_PRICING, _LOADED_QUOTAS = load_pricing()
PRICING: Dict[str, int] = _LOADED_PRICING
TIER_QUOTAS: Dict[str, Dict[str, Optional[int]]] = _LOADED_QUOTAS

# Monthly subscription cost per tier
TIER_COSTS: Dict[str, float] = {
    "starter": float(PRICING.get("starter", DEFAULT_PRICING["starter"])),
    "growth": float(PRICING.get("growth", DEFAULT_PRICING["growth"])),
    "pro": float(PRICING.get("pro", DEFAULT_PRICING["pro"])),
    "enterprise": float(PRICING.get("enterprise", DEFAULT_PRICING["enterprise"])),
}

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _current_month_start() -> datetime:
    """Return the first day of the current month (UTC)."""
    now = datetime.now(timezone.utc)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


async def _org_plan(session: AsyncSession, org_id: str) -> str:
    """Return the plan slug for the given org (default 'starter')."""
    result = await session.execute(
        text("SELECT plan FROM organizations WHERE id = :oid"),
        {"oid": uuid.UUID(org_id)},
    )
    row = result.fetchone()
    if row is None:
        return "starter"
    return row[0].lower()


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


async def check_quota(
    session: AsyncSession,
    org_id: str,
    resource: str = "builds",
) -> Dict[str, Any]:
    """
    Check whether *org_id* still has remaining quota for *resource*.

    Parameters
    ----------
    session : AsyncSession
        Active database session.
    org_id : str
        Organization UUID.
    resource : str
        One of ``"builds"``, ``"tokens"``, ``"api_requests"``.

    Returns
    -------
    dict
        ``{"allowed": bool, "used": int, "limit": int | None, "plan": str}``
        ``limit`` is ``None`` for enterprise (unlimited).
    """
    plan = await _org_plan(session, org_id)
    quota_key = resource
    if resource == "tokens":
        quota_key = "tokens_k"
    elif resource == "api_requests":
        quota_key = "api_requests"

    tier = TIER_QUOTAS.get(plan, TIER_QUOTAS["starter"])
    limit = tier.get(quota_key)  # None for enterprise

    month_start = _current_month_start()

    # Query usage from billing_events
    if resource == "builds":
        result = await session.execute(
            text(
                "SELECT COUNT(*) FROM billing_events "
                "WHERE org_id = :oid AND event_type = 'build' "
                "AND created_at >= :since"
            ),
            {"oid": uuid.UUID(org_id), "since": month_start},
        )
    elif resource == "tokens":
        result = await session.execute(
            text(
                "SELECT COALESCE(SUM((meta->>'token_cost')::INTEGER), 0) "
                "FROM billing_events "
                "WHERE org_id = :oid AND event_type = 'build' "
                "AND created_at >= :since"
            ),
            {"oid": uuid.UUID(org_id), "since": month_start},
        )
    else:  # api_requests
        result = await session.execute(
            text(
                "SELECT COUNT(*) FROM billing_events "
                "WHERE org_id = :oid AND event_type = 'api_call' "
                "AND created_at >= :since"
            ),
            {"oid": uuid.UUID(org_id), "since": month_start},
        )

    row = result.fetchone()
    used = int(row[0]) if row else 0

    # Convert tokens_k (in thousands) to raw tokens for comparison
    if resource == "tokens" and limit is not None:
        limit = limit * 1000

    allowed = limit is None or used < limit

    return {
        "allowed": allowed,
        "used": used,
        "limit": limit,
        "plan": plan,
    }


async def record_build(
    session: AsyncSession,
    org_id: str,
    token_cost: int,
    build_duration_ms: int,
    project_id: Optional[str] = None,
) -> str:
    """
    Record a build event in billing_events.

    Parameters
    ----------
    session : AsyncSession
    org_id : str
    token_cost : int
        Total tokens consumed by the build.
    build_duration_ms : int
        Build duration in milliseconds.
    project_id : str | None
        Optional project UUID.

    Returns
    -------
    str
        The billing event UUID.
    """
    event_id = str(uuid.uuid4())
    meta = {
        "token_cost": token_cost,
        "build_duration_ms": build_duration_ms,
    }

    # Compute cost estimate based on token usage (rough: $0.00001/token)
    amount = float(Decimal(str(token_cost)) * Decimal("0.00001"))
    amount = float(Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))

    await session.execute(
        text(
            "INSERT INTO billing_events (id, org_id, project_id, event_type, amount, currency, meta) "
            "VALUES (:id, :org_id, :project_id, :event_type, :amount, 'USD', :meta)"
        ),
        {
            "id": uuid.UUID(event_id),
            "org_id": uuid.UUID(org_id),
            "project_id": uuid.UUID(project_id) if project_id else None,
            "event_type": "build",
            "amount": amount,
            "meta": json.dumps(meta),
        },
    )
    return event_id


async def record_api_call(
    session: AsyncSession,
    org_id: str,
    endpoint: str,
    project_id: Optional[str] = None,
) -> str:
    """
    Record an API call event in billing_events.

    Parameters
    ----------
    session : AsyncSession
    org_id : str
    endpoint : str
        The API endpoint that was called.
    project_id : str | None

    Returns
    -------
    str
        The billing event UUID.
    """
    event_id = str(uuid.uuid4())
    meta = {"endpoint": endpoint}

    await session.execute(
        text(
            "INSERT INTO billing_events (id, org_id, project_id, event_type, amount, currency, meta) "
            "VALUES (:id, :org_id, :project_id, :event_type, 0, 'USD', :meta)"
        ),
        {
            "id": uuid.UUID(event_id),
            "org_id": uuid.UUID(org_id),
            "project_id": uuid.UUID(project_id) if project_id else None,
            "event_type": "api_call",
            "meta": json.dumps(meta),
        },
    )
    return event_id


async def get_monthly_usage(
    session: AsyncSession,
    org_id: str,
) -> Dict[str, Any]:
    """
    Return current month usage for *org_id*.

    Returns
    -------
    dict
        ``{"builds": int, "tokens": int, "api_requests": int, "cost_usd": float}``
    """
    month_start = _current_month_start()

    # Builds count
    builds_result = await session.execute(
        text(
            "SELECT COUNT(*) FROM billing_events "
            "WHERE org_id = :oid AND event_type = 'build' AND created_at >= :since"
        ),
        {"oid": uuid.UUID(org_id), "since": month_start},
    )
    builds = int(builds_result.scalar()) or 0

    # Token usage
    tokens_result = await session.execute(
        text(
            "SELECT COALESCE(SUM((meta->>'token_cost')::INTEGER), 0) "
            "FROM billing_events "
            "WHERE org_id = :oid AND event_type = 'build' AND created_at >= :since"
        ),
        {"oid": uuid.UUID(org_id), "since": month_start},
    )
    tokens = int(tokens_result.scalar()) or 0

    # API call count
    api_result = await session.execute(
        text(
            "SELECT COUNT(*) FROM billing_events "
            "WHERE org_id = :oid AND event_type = 'api_call' AND created_at >= :since"
        ),
        {"oid": uuid.UUID(org_id), "since": month_start},
    )
    api_calls = int(api_result.scalar()) or 0

    # Total billed amount
    cost_result = await session.execute(
        text(
            "SELECT COALESCE(SUM(amount), 0) FROM billing_events "
            "WHERE org_id = :oid AND created_at >= :since"
        ),
        {"oid": uuid.UUID(org_id), "since": month_start},
    )
    cost = float(cost_result.scalar()) or 0.0

    plan = await _org_plan(session, org_id)

    return {
        "builds": builds,
        "tokens": tokens,
        "api_requests": api_calls,
        "cost_usd": cost,
        "plan": plan,
    }


async def get_monthly_cost(
    session: AsyncSession,
    org_id: str,
) -> Dict[str, Any]:
    """
    Calculate total monthly cost for *org_id* (subscription + usage).

    Returns
    -------
    dict
        ``{"subscription": float, "usage": float, "total": float}``
    """
    plan = await _org_plan(session, org_id)
    subscription = TIER_COSTS.get(plan, 0.0)

    month_start = _current_month_start()
    usage_result = await session.execute(
        text(
            "SELECT COALESCE(SUM(amount), 0) FROM billing_events "
            "WHERE org_id = :oid AND created_at >= :since"
        ),
        {"oid": uuid.UUID(org_id), "since": month_start},
    )
    usage = float(usage_result.scalar()) or 0.0

    return {
        "subscription": subscription,
        "usage": usage,
        "total": subscription + usage,
        "plan": plan,
    }
