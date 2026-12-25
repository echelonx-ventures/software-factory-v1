"""
CEO Dashboard for AI Production OS.

Aggregates key business and operational metrics from the database:
builds, success rates, costs, revenue, model utilization, and errors.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy import func, text
from sqlalchemy.ext.asyncio import AsyncSession


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _safe_float(val: Any) -> float:
    """Safely convert a value to float, handling Decimal and None."""
    if val is None:
        return 0.0
    if isinstance(val, Decimal):
        return float(val)
    return float(val)


# ============================================================================
# Overview
# ============================================================================

async def get_overview(session: AsyncSession) -> Dict[str, Any]:
    """
    Key operational metrics:
    - Total builds (today, this week, this month)
    - Success rate (%)
    - Average build time
    - Total cost today/week/month
    - Queue depth
    - Active projects
    """
    now = _now_utc()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = today_start - timedelta(days=today_start.weekday())
    month_start = today_start.replace(day=1)

    # Builds today
    builds_today = await _count_builds(session, today_start)
    builds_week = await _count_builds(session, week_start)
    builds_month = await _count_builds(session, month_start)

    # Success rate (last 30 days)
    success_rate = await _success_rate(session)

    # Average build time (last 30 days)
    avg_build_time = await _avg_build_time(session)

    # Costs
    cost_today = await _cost_period(session, today_start)
    cost_week = await _cost_period(session, week_start)
    cost_month = await _cost_period(session, month_start)

    # Queue depth (pending/queued tasks)
    queue_depth = await _queue_depth(session)

    # Active projects (status != 'completed' and != 'failed')
    active_projects = await _active_projects(session)

    return {
        "builds": {
            "today": builds_today,
            "this_week": builds_week,
            "this_month": builds_month,
        },
        "success_rate_pct": round(success_rate, 2),
        "avg_build_time_ms": round(avg_build_time, 0),
        "costs": {
            "today_usd": round(cost_today, 2),
            "week_usd": round(cost_week, 2),
            "month_usd": round(cost_month, 2),
        },
        "queue_depth": queue_depth,
        "active_projects": active_projects,
        "generated_at": now.isoformat(),
    }


async def _count_builds(session: AsyncSession, since: datetime) -> int:
    result = await session.execute(
        text(
            "SELECT COUNT(*) FROM agent_runs WHERE created_at >= :since"
        ),
        {"since": since},
    )
    return result.scalar() or 0


async def _success_rate(session: AsyncSession) -> float:
    result = await session.execute(
        text(
            "SELECT COUNT(*) FROM agent_runs WHERE status = 'done' AND created_at >= :since"
        ),
        {"since": _now_utc() - timedelta(days=30)},
    )
    total = result.scalar() or 0

    result = await session.execute(
        text(
            "SELECT COUNT(*) FROM agent_runs WHERE status IN ('done', 'completed') AND created_at >= :since"
        ),
        {"since": _now_utc() - timedelta(days=30)},
    )
    success = result.scalar() or 0

    if total == 0:
        return 0.0
    return (success / total) * 100


async def _avg_build_time(session: AsyncSession) -> float:
    result = await session.execute(
        text(
            "SELECT AVG(runtime_ms) FROM agent_runs "
            "WHERE created_at >= :since AND runtime_ms > 0"
        ),
        {"since": _now_utc() - timedelta(days=30)},
    )
    return _safe_float(result.scalar())


async def _cost_period(session: AsyncSession, since: datetime) -> float:
    result = await session.execute(
        text(
            "SELECT COALESCE(SUM(amount), 0) FROM billing_events WHERE created_at >= :since"
        ),
        {"since": since},
    )
    return _safe_float(result.scalar())


async def _queue_depth(session: AsyncSession) -> int:
    result = await session.execute(
        text("SELECT COUNT(*) FROM tasks WHERE status IN ('queued', 'pending')")
    )
    return result.scalar() or 0


async def _active_projects(session: AsyncSession) -> int:
    result = await session.execute(
        text(
            "SELECT COUNT(*) FROM projects WHERE status NOT IN ('completed', 'failed', 'archived')"
        )
    )
    return result.scalar() or 0


# ============================================================================
# Revenue Metrics
# ============================================================================

async def get_revenue_metrics(session: AsyncSession) -> Dict[str, Any]:
    """
    Revenue metrics from billing_events:
    - MRR, ARR
    - New customers this month
    - Churn rate
    - LTV:CAC ratio (estimated)
    """
    now = _now_utc()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    last_month_start = (month_start - timedelta(days=1)).replace(day=1)

    # MRR: sum of subscription-type billing events this month
    mrr_result = await session.execute(
        text(
            "SELECT COALESCE(SUM(amount), 0) FROM billing_events "
            "WHERE event_type = 'subscription' AND created_at >= :since"
        ),
        {"since": month_start},
    )
    mrr = _safe_float(mrr_result.scalar())

    # ARR = MRR * 12
    arr = mrr * 12

    # New customers this month (new orgs created)
    new_customers = await session.execute(
        text(
            "SELECT COUNT(*) FROM organizations WHERE created_at >= :since"
        ),
        {"since": month_start},
    )
    new_customers = new_customers.scalar() or 0

    # Churn rate: cancelled orgs / total orgs
    total_orgs_result = await session.execute(
        text("SELECT COUNT(*) FROM organizations WHERE status = 'active'")
    )
    total_orgs = total_orgs_result.scalar() or 1

    churned_result = await session.execute(
        text(
            "SELECT COUNT(*) FROM organizations WHERE status = 'cancelled' "
            "AND updated_at >= :since OR status_updated_at >= :since"
        ),
        {"since": month_start},
    )
    churned = churned_result.scalar() or 0
    churn_rate = (churned / total_orgs) * 100 if total_orgs > 0 else 0.0

    # LTV:CAC ratio estimation
    # LTV = average revenue per customer / churn rate
    # CAC = total marketing spend / new customers (estimated from billing)
    total_revenue = await session.execute(
        text(
            "SELECT COALESCE(SUM(amount), 0) FROM billing_events "
            "WHERE event_type IN ('subscription', 'build', 'api_call')"
        )
    )
    total_revenue = _safe_float(total_revenue.scalar())

    all_orgs = await session.execute(
        text("SELECT COUNT(*) FROM organizations")
    )
    all_org_count = all_orgs.scalar() or 1

    avg_revenue_per_customer = total_revenue / all_org_count if all_org_count > 0 else 0

    # Simple LTV:CAC estimate (assumes CAC ~ 0.3 * LTV as baseline)
    churn_decimal = churn_rate / 100 if churn_rate > 0 else 0.05
    ltv = avg_revenue_per_customer / churn_decimal if churn_decimal > 0 else 0
    cac_estimate = avg_revenue_per_customer * 0.3
    ltv_cac = ltv / cac_estimate if cac_estimate > 0 else 0

    return {
        "mrr_usd": round(mrr, 2),
        "arr_usd": round(arr, 2),
        "new_customers_this_month": new_customers,
        "churn_rate_pct": round(churn_rate, 2),
        "ltv_cac_ratio": round(ltv_cac, 2),
        "avg_revenue_per_customer": round(avg_revenue_per_customer, 2),
        "generated_at": now.isoformat(),
    }


# ============================================================================
# Build Trends
# ============================================================================

async def get_build_trends(session: AsyncSession) -> Dict[str, Any]:
    """Build trends over the last 30 days."""
    result = await session.execute(
        text(
            "SELECT DATE(created_at) as day, COUNT(*) as builds, "
            "COUNT(CASE WHEN status IN ('done', 'completed') THEN 1 END) as successful, "
            "COUNT(CASE WHEN status = 'failed' THEN 1 END) as failed, "
            "AVG(runtime_ms) as avg_time_ms, "
            "COALESCE(SUM(cost_estimate), 0) as total_cost "
            "FROM agent_runs "
            "WHERE created_at >= :since "
            "GROUP BY DATE(created_at) ORDER BY day ASC"
        ),
        {"since": _now_utc() - timedelta(days=30)},
    )
    rows = result.fetchall()

    daily: List[Dict[str, Any]] = []
    for row in rows:
        daily.append({
            "date": str(row[0]),
            "builds": row[1],
            "successful": row[2],
            "failed": row[3],
            "avg_time_ms": round(_safe_float(row[4]), 0),
            "total_cost": round(_safe_float(row[5]), 4),
        })

    # Totals
    total_builds = sum(d["builds"] for d in daily)
    total_successful = sum(d["successful"] for d in daily)
    total_failed = sum(d["failed"] for d in daily)

    return {
        "period": "30_days",
        "daily": daily,
        "totals": {
            "builds": total_builds,
            "successful": total_successful,
            "failed": total_failed,
            "success_rate_pct": round((total_successful / max(total_builds, 1)) * 100, 2),
        },
        "generated_at": _now_utc().isoformat(),
    }


# ============================================================================
# Model Utilization
# ============================================================================

async def get_model_utilization(session: AsyncSession) -> Dict[str, Any]:
    """Which models are most used, cost per model."""
    result = await session.execute(
        text(
            "SELECT model_name, COUNT(*) as runs, "
            "SUM(prompt_tokens) as total_prompt_tokens, "
            "SUM(completion_tokens) as total_completion_tokens, "
            "COALESCE(SUM(cost_estimate), 0) as total_cost, "
            "AVG(runtime_ms) as avg_runtime_ms "
            "FROM agent_runs "
            "WHERE model_name IS NOT NULL "
            "GROUP BY model_name ORDER BY total_cost DESC"
        )
    )
    rows = result.fetchall()

    models: List[Dict[str, Any]] = []
    for row in rows:
        models.append({
            "model": row[0],
            "runs": row[1],
            "total_prompt_tokens": row[2] or 0,
            "total_completion_tokens": row[3] or 0,
            "total_cost_usd": round(_safe_float(row[4]), 4),
            "avg_runtime_ms": round(_safe_float(row[5]), 0),
        })

    total_runs = sum(m["runs"] for m in models)

    return {
        "models": models,
        "total_runs": total_runs,
        "generated_at": _now_utc().isoformat(),
    }


# ============================================================================
# Error Summary
# ============================================================================

async def get_error_summary(session: AsyncSession) -> Dict[str, Any]:
    """Most common errors and error trends."""
    # Top errors by type/message
    result = await session.execute(
        text(
            "SELECT COALESCE(status, 'unknown') as error_type, COUNT(*) as occurrences, "
            "MAX(created_at) as last_seen "
            "FROM agent_runs "
            "WHERE status IN ('failed', 'error') "
            "GROUP BY status ORDER BY occurrences DESC LIMIT 20"
        )
    )
    error_rows = result.fetchall()

    errors: List[Dict[str, Any]] = []
    for row in error_rows:
        errors.append({
            "type": row[0],
            "occurrences": row[1],
            "last_seen": str(row[2]),
        })

    # Error trend (last 30 days)
    trend = await session.execute(
        text(
            "SELECT DATE(created_at) as day, COUNT(*) as errors "
            "FROM agent_runs WHERE status IN ('failed', 'error') "
            "AND created_at >= :since "
            "GROUP BY DATE(created_at) ORDER BY day ASC"
        ),
        {"since": _now_utc() - timedelta(days=30)},
    )
    trend_rows = trend.fetchall()

    error_trend: List[Dict[str, Any]] = [
        {"date": str(r[0]), "errors": r[1]} for r in trend_rows
    ]

    return {
        "top_errors": errors,
        "trend": error_trend,
        "generated_at": _now_utc().isoformat(),
    }
