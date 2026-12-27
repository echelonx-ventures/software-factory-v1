"""
Cost Analytics for AI Production OS.

Tracks and analyzes build costs, project cost trends, monthly org costs,
module-level costs, model-level costs, and project cost estimation.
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
    if val is None:
        return 0.0
    if isinstance(val, Decimal):
        return float(val)
    return float(val)


# ---------------------------------------------------------------------------
# Per-model pricing estimates (USD per 1K tokens)
# ---------------------------------------------------------------------------

MODEL_PRICING: Dict[str, Dict[str, float]] = {
    "phi4": {"prompt": 0.0003, "completion": 0.0006},
    "qwen3-coder-next": {"prompt": 0.0005, "completion": 0.0010},
    "codestral": {"prompt": 0.0002, "completion": 0.0006},
    "deepseek-coder:6.7b": {"prompt": 0.0001, "completion": 0.0002},
    "gemma4": {"prompt": 0.0002, "completion": 0.0004},
    "llama3:8b": {"prompt": 0.0001, "completion": 0.0002},
}

# Default pricing for unknown models
DEFAULT_PRICING = {"prompt": 0.0003, "completion": 0.0006}

# Average tokens per build module (rough estimates)
# Runs in projects of the organizations a user belongs to
_VISIBLE_RUNS = (
    "project_id IN (SELECT p.id FROM projects p "
    "JOIN org_members om ON om.org_id = p.org_id WHERE om.user_id = :uid) "
)

MODULE_TOKEN_ESTIMATES: Dict[str, Dict[str, int]] = {
    "planner": {"prompt": 5000, "completion": 3000},
    "database": {"prompt": 8000, "completion": 6000},
    "backend": {"prompt": 15000, "completion": 12000},
    "frontend": {"prompt": 12000, "completion": 10000},
    "payments": {"prompt": 10000, "completion": 8000},
    "notifications": {"prompt": 5000, "completion": 4000},
    "qa": {"prompt": 8000, "completion": 5000},
    "deploy": {"prompt": 5000, "completion": 3000},
    "mobile_ui": {"prompt": 12000, "completion": 10000},
    "copywriting": {"prompt": 3000, "completion": 5000},
    "seo": {"prompt": 3000, "completion": 3000},
    "workflow_engine": {"prompt": 10000, "completion": 8000},
}


# ============================================================================
# Build Cost
# ============================================================================

async def get_build_cost(project_id: str, session: AsyncSession) -> Dict[str, Any]:
    """
    Get total cost for a project build including:
    - Token costs per model
    - Build duration cost
    - Failed builds wasted cost
    """
    # Agent runs for this project
    runs_result = await session.execute(
        text(
            "SELECT id, model_name, prompt_tokens, completion_tokens, "
            "cost_estimate, runtime_ms, status, module_key "
            "FROM agent_runs WHERE project_id = :pid"
        ),
        {"pid": project_id},
    )
    runs = runs_result.fetchall()

    total_token_cost = 0.0
    total_wasted_cost = 0.0
    total_duration_ms = 0
    per_model_costs: Dict[str, float] = {}
    per_module_costs: Dict[str, float] = {}
    module_runs: Dict[str, int] = {}

    for run in runs:
        run_id, model, prompt_toks, completion_toks, cost_est, runtime, status, module = run
        run_cost = _safe_float(cost_est)

        # If cost_estimate is 0, compute from tokens
        if run_cost == 0 and (prompt_toks or completion_toks):
            pricing = MODEL_PRICING.get(model or "", DEFAULT_PRICING)
            run_cost = (
                (prompt_toks or 0) / 1000 * pricing["prompt"]
                + (completion_toks or 0) / 1000 * pricing["completion"]
            )

        total_token_cost += run_cost
        total_duration_ms += runtime or 0

        if model:
            per_model_costs[model] = per_model_costs.get(model, 0.0) + run_cost

        if module:
            per_module_costs[module] = per_module_costs.get(module, 0.0) + run_cost
            module_runs[module] = module_runs.get(module, 0) + 1

        # Failed builds: wasted cost
        if status in ("failed", "error"):
            total_wasted_cost += run_cost

    return {
        "project_id": project_id,
        "total_build_cost_usd": round(total_token_cost, 4),
        "total_duration_ms": total_duration_ms,
        "total_duration_s": round(total_duration_ms / 1000, 1),
        "total_wasted_cost_usd": round(total_wasted_cost, 4),
        "cost_by_model": {k: round(v, 4) for k, v in per_model_costs.items()},
        "cost_by_module": {k: round(v, 4) for k, v in per_module_costs.items()},
        "module_runs": module_runs,
        "total_runs": len(runs),
        "failed_runs": sum(1 for r in runs if r[6] in ("failed", "error")),
        "generated_at": _now_utc().isoformat(),
    }


# ============================================================================
# Project Cost Trend
# ============================================================================

async def get_project_cost_trend(project_id: str, session: AsyncSession) -> Dict[str, Any]:
    """Get cost over time for a project."""
    result = await session.execute(
        text(
            "SELECT DATE(created_at) as day, COUNT(*) as runs, "
            "COALESCE(SUM(cost_estimate), 0) as daily_cost, "
            "AVG(runtime_ms) as avg_runtime "
            "FROM agent_runs "
            "WHERE project_id = :pid AND created_at >= :since "
            "GROUP BY DATE(created_at) ORDER BY day ASC"
        ),
        {
            "pid": project_id,
            "since": _now_utc() - timedelta(days=90),
        },
    )
    rows = result.fetchall()

    daily: List[Dict[str, Any]] = []
    for row in rows:
        daily.append({
            "date": str(row[0]),
            "runs": row[1],
            "cost_usd": round(_safe_float(row[2]), 4),
            "avg_runtime_ms": round(_safe_float(row[3]), 0),
        })

    return {
        "project_id": project_id,
        "daily": daily,
        "generated_at": _now_utc().isoformat(),
    }


# ============================================================================
# Org Monthly Cost
# ============================================================================

async def get_org_monthly_cost(org_id: str, session: AsyncSession) -> Dict[str, Any]:
    """Get total org cost for the current month."""
    now = _now_utc()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    # Total cost this month from billing_events
    billing_result = await session.execute(
        text(
            "SELECT COALESCE(SUM(amount), 0) FROM billing_events "
            "WHERE org_id = :oid AND created_at >= :since"
        ),
        {"oid": org_id, "since": month_start},
    )
    billing_total = _safe_float(billing_result.scalar())

    # Cost from agent_runs this month
    runs_result = await session.execute(
        text(
            "SELECT COALESCE(SUM(cost_estimate), 0), COUNT(*) "
            "FROM agent_runs "
            "WHERE project_id IN (SELECT id FROM projects WHERE org_id = :oid) "
            "AND created_at >= :since"
        ),
        {"oid": org_id, "since": month_start},
    )
    runs_row = runs_result.fetchone()
    runs_cost = _safe_float(runs_row[0]) if runs_row else 0.0
    runs_count = runs_row[1] if runs_row else 0

    # Subscription cost
    sub_result = await session.execute(
        text("SELECT plan FROM organizations WHERE id = :oid"),
        {"oid": org_id},
    )
    plan_row = sub_result.fetchone()
    plan = plan_row[0] if plan_row else "starter"

    subscription_costs = {
        "starter": 199.0,
        "growth": 999.0,
        "pro": 2999.0,
        "enterprise": 10000.0,
    }
    subscription = subscription_costs.get(plan, 199.0)

    total = billing_total + runs_cost

    return {
        "org_id": org_id,
        "month": now.strftime("%Y-%m"),
        "subscription_usd": subscription,
        "usage_cost_usd": round(total, 4),
        "total_cost_usd": round(subscription + total, 4),
        "build_runs": runs_count,
        "plan": plan,
        "generated_at": _now_utc().isoformat(),
    }


# ============================================================================
# Cost by Module
# ============================================================================

async def get_cost_by_module(session: AsyncSession, user_id: str) -> Dict[str, Any]:
    """Which modules cost the most overall."""
    result = await session.execute(
        text(
            "SELECT module_key, COUNT(*) as runs, "
            "COALESCE(SUM(cost_estimate), 0) as total_cost, "
            "AVG(runtime_ms) as avg_runtime_ms "
            "FROM agent_runs "
            "WHERE module_key IS NOT NULL AND " + _VISIBLE_RUNS +
            "GROUP BY module_key ORDER BY total_cost DESC"
        ),
        {"uid": user_id},
    )
    rows = result.fetchall()

    modules: List[Dict[str, Any]] = []
    for row in rows:
        modules.append({
            "module": row[0],
            "runs": row[1],
            "total_cost_usd": round(_safe_float(row[2]), 4),
            "avg_runtime_ms": round(_safe_float(row[3]), 0),
        })

    return {
        "modules": modules,
        "generated_at": _now_utc().isoformat(),
    }


# ============================================================================
# Cost by Model
# ============================================================================

async def get_cost_by_model(session: AsyncSession, user_id: str) -> Dict[str, Any]:
    """Which models cost the most overall."""
    result = await session.execute(
        text(
            "SELECT model_name, COUNT(*) as runs, "
            "SUM(prompt_tokens) as total_prompt, "
            "SUM(completion_tokens) as total_completion, "
            "COALESCE(SUM(cost_estimate), 0) as total_cost, "
            "AVG(runtime_ms) as avg_runtime_ms "
            "FROM agent_runs "
            "WHERE model_name IS NOT NULL AND " + _VISIBLE_RUNS +
            "GROUP BY model_name ORDER BY total_cost DESC"
        ),
        {"uid": user_id},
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

    return {
        "models": models,
        "generated_at": _now_utc().isoformat(),
    }


# ============================================================================
# Estimate Project Cost
# ============================================================================

async def estimate_project_cost(prompt: str, session: AsyncSession) -> Dict[str, Any]:
    """
    Estimate cost before build based on prompt analysis.

    Analyzes the prompt to determine project type and estimated modules,
    then calculates token costs using model pricing data.
    """
    p = prompt.lower()

    # Determine project type
    if any(x in p for x in ["saas", "crm", "booking", "marketplace"]):
        project_type = "saas"
        modules = ["planner", "database", "backend", "frontend", "payments", "notifications", "qa", "deploy"]
    elif any(x in p for x in ["android", "ios", "mobile"]):
        project_type = "mobile_app"
        modules = ["planner", "backend", "database", "mobile_ui", "qa", "deploy"]
    elif any(x in p for x in ["landing", "sales page", "hero page"]):
        project_type = "landing_page"
        modules = ["planner", "frontend", "copywriting", "seo", "qa", "deploy"]
    elif any(x in p for x in ["automation", "bot", "workflow"]):
        project_type = "automation"
        modules = ["planner", "workflow_engine", "backend", "notifications", "qa"]
    else:
        project_type = "default"
        modules = ["planner", "backend", "frontend", "qa"]

    # Model recommendations
    model_recommends = {
        "planner": "phi4",
        "database": "deepseek-coder:6.7b",
        "backend": "codestral",
        "frontend": "qwen3-coder-next",
        "mobile_ui": "qwen3-coder-next",
        "copywriting": "gemma4",
        "seo": "gemma4",
        "payments": "codestral",
        "notifications": "codestral",
        "workflow_engine": "codestral",
        "qa": "llama3:8b",
        "deploy": "phi4",
    }

    # Estimate per module
    module_estimates = []
    total_prompt_tokens = 0
    total_completion_tokens = 0
    total_cost = 0.0

    for module in modules:
        model = model_recommends.get(module, "phi4")
        tokens = MODULE_TOKEN_ESTIMATES.get(module, {"prompt": 5000, "completion": 3000})
        pricing = MODEL_PRICING.get(model, DEFAULT_PRICING)

        prompt_cost = tokens["prompt"] / 1000 * pricing["prompt"]
        completion_cost = tokens["completion"] / 1000 * pricing["completion"]
        module_cost = prompt_cost + completion_cost

        total_prompt_tokens += tokens["prompt"]
        total_completion_tokens += tokens["completion"]
        total_cost += module_cost

        module_estimates.append({
            "module": module,
            "model": model,
            "estimated_prompt_tokens": tokens["prompt"],
            "estimated_completion_tokens": tokens["completion"],
            "estimated_cost_usd": round(module_cost, 4),
        })

    # Add buffer for retries and failed builds (20%)
    buffer = total_cost * 0.20
    total_with_buffer = total_cost + buffer

    return {
        "project_type": project_type,
        "estimated_modules": len(modules),
        "module_estimates": module_estimates,
        "total_prompt_tokens": total_prompt_tokens,
        "total_completion_tokens": total_completion_tokens,
        "estimated_base_cost_usd": round(total_cost, 4),
        "buffer_20pct_usd": round(buffer, 4),
        "estimated_total_cost_usd": round(total_with_buffer, 4),
        "generated_at": _now_utc().isoformat(),
    }
