"""
Cache warming for AI Production OS.

Pre-populates cache on service startup and schedules periodic refresh
to keep hot data ready.

Warm-on-startup tasks:
- Org settings for all active orgs
- Dashboard data for top orgs (by project count)
- Template catalog
- Model configuration

Scheduled refresh (via background tasks):
- Dashboard data: every 5 minutes
- Org settings: every 30 minutes
- Template catalog: every 30 minutes
- Model configuration: every 60 minutes
"""

from __future__ import annotations

import asyncio
import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.cache import (
    CACHE_TTL_DASHBOARD,
    CACHE_TTL_DEFAULT,
    CACHE_TTL_METRICS,
    get as cache_get,
    multi_set,
    set as cache_set,
    cache_key_raw,
)
from core.cache_warmer import logger  # noqa: F401 -- ensure logger is available

logger = structlog.get_logger("cache_warmer")

# ============================================================================
# Configuration
# ============================================================================

CACHE_WARMER_ENABLED: bool = os.getenv("CACHE_WARMER_ENABLED", "true").lower() == "true"
CACHE_WARMER_TOP_ORGS: int = int(os.getenv("CACHE_WARMER_TOP_ORGS", "20"))

WARM_INTERVAL_DASHBOARD: int = int(os.getenv("WARM_INTERVAL_DASHBOARD", "300"))
WARM_INTERVAL_ORG_SETTINGS: int = int(os.getenv("WARM_INTERVAL_ORG_SETTINGS", "1800"))
WARM_INTERVAL_TEMPLATES: int = int(os.getenv("WARM_INTERVAL_TEMPLATES", "1800"))
WARM_INTERVAL_MODELS: int = int(os.getenv("WARM_INTERVAL_MODELS", "3600"))

# ============================================================================
# Background task registry
# ============================================================================

_background_tasks: List[asyncio.Task] = []


# ============================================================================
# Startup warm
# ============================================================================


async def warm_on_startup(session_factory: Any) -> Dict[str, int]:
    """
    Pre-populate cache on service startup.

    Returns a dict with counts of items warmed per category.
    All failures are graceful -- they are logged and skipped.
    """
    results: Dict[str, int] = {
        "org_settings": 0,
        "dashboard_overview": 0,
        "templates": 0,
        "models": 0,
        "errors": 0,
    }

    if not CACHE_WARMER_ENABLED:
        logger.info("cache_warmer_disabled")
        return results

    start = time.monotonic()
    logger.info("cache_warming_start")

    try:
        # 1. Warm org settings for all active orgs
        async with session_factory() as session:
            org_ids = await _get_active_org_ids(session)
            logger.info("found_active_orgs", count=len(org_ids))

        for org_id in org_ids:
            try:
                success = await _warm_org_settings(org_id, session_factory)
                if success:
                    results["org_settings"] += 1
            except Exception as exc:
                logger.warning("warm_org_settings_failed", org_id=org_id, error=str(exc))
                results["errors"] += 1

        # 2. Warm dashboard data for top orgs
        async with session_factory() as session:
            top_orgs = await _get_top_orgs(session, limit=CACHE_WARMER_TOP_ORGS)
            logger.info("found_top_orgs", count=len(top_orgs))

        for org_id in top_orgs:
            try:
                success = await _warm_dashboard_overview(org_id, session_factory)
                if success:
                    results["dashboard_overview"] += 1
            except Exception as exc:
                logger.warning("warm_dashboard_failed", org_id=org_id, error=str(exc))
                results["errors"] += 1

        # 3. Warm template catalog
        try:
            results["templates"] = await _warm_templates()
        except Exception as exc:
            logger.warning("warm_templates_failed", error=str(exc))
            results["errors"] += 1

        # 4. Warm model configuration
        try:
            results["models"] = await _warm_model_config()
        except Exception as exc:
            logger.warning("warm_models_failed", error=str(exc))
            results["errors"] += 1

    except Exception as exc:
        logger.error("cache_warming_error", error=str(exc), exc_info=True)
        results["errors"] += 1

    elapsed_ms = int((time.monotonic() - start) * 1000)
    logger.info(
        "cache_warming_complete",
        results=results,
        elapsed_ms=elapsed_ms,
    )
    return results


# ============================================================================
# Scheduled refresh tasks
# ============================================================================


def start_background_warming(session_factory: Any) -> None:
    """
    Start periodic background warming tasks.

    Called during app startup via ``@app.on_event("startup")``.
    """
    if not CACHE_WARMER_ENABLED:
        return

    # Dashboard refresh every 5 minutes
    task = asyncio.create_task(
        _scheduled_refresh(
            interval=WARM_INTERVAL_DASHBOARD,
            fn=lambda: _refresh_dashboard(session_factory),
            name="dashboard-refresh",
        )
    )
    _background_tasks.append(task)

    # Org settings refresh every 30 minutes
    task = asyncio.create_task(
        _scheduled_refresh(
            interval=WARM_INTERVAL_ORG_SETTINGS,
            fn=lambda: _refresh_org_settings(session_factory),
            name="org-settings-refresh",
        )
    )
    _background_tasks.append(task)

    # Template catalog refresh every 30 minutes
    task = asyncio.create_task(
        _scheduled_refresh(
            interval=WARM_INTERVAL_TEMPLATES,
            fn=_refresh_templates,
            name="templates-refresh",
        )
    )
    _background_tasks.append(task)

    # Model configuration refresh every 60 minutes
    task = asyncio.create_task(
        _scheduled_refresh(
            interval=WARM_INTERVAL_MODELS,
            fn=_refresh_model_config,
            name="models-refresh",
        )
    )
    _background_tasks.append(task)

    logger.info(
        "background_warming_started",
        dashboard_interval=WARM_INTERVAL_DASHBOARD,
        org_settings_interval=WARM_INTERVAL_ORG_SETTINGS,
    )


async def _scheduled_refresh(
    interval: int,
    fn: Any,
    name: str,
) -> None:
    """Run a refresh function every *interval* seconds."""
    while True:
        try:
            await asyncio.sleep(interval)
            start = time.monotonic()
            await fn()
            elapsed_ms = int((time.monotonic() - start) * 1000)
            logger.info("scheduled_refresh_complete", task=name, elapsed_ms=elapsed_ms)
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.error("scheduled_refresh_error", task=name, error=str(exc))


# ============================================================================
# Individual warm functions
# ============================================================================


async def _get_active_org_ids(session: AsyncSession) -> List[str]:
    """Fetch all active org IDs."""
    result = await session.execute(
        text("SELECT id::text FROM organizations WHERE status = 'active' ORDER BY created_at DESC")
    )
    return [row[0] for row in result.fetchall()]


async def _get_top_orgs(session: AsyncSession, limit: int = 20) -> List[str]:
    """Fetch top org IDs by project count."""
    result = await session.execute(
        text(
            "SELECT org_id::text FROM projects "
            "WHERE status NOT IN ('deleted', 'failed') "
            "GROUP BY org_id "
            "ORDER BY COUNT(*) DESC "
            "LIMIT :limit"
        ),
        {"limit": limit},
    )
    return [row[0] for row in result.fetchall()]


async def _warm_org_settings(org_id: str, session_factory: Any) -> bool:
    """Warm org settings cache for a single org."""
    from core.query_cache import _org_settings_key

    try:
        async with session_factory() as session:
            result = await session.execute(
                text(
                    "SELECT name, slug, plan, status, "
                    "(SELECT COUNT(*) FROM projects WHERE org_id = :oid AND status NOT IN ('deleted', 'failed')) as project_count "
                    "FROM organizations WHERE id = :oid"
                ),
                {"oid": org_id},
            )
            row = result.fetchone()
            if row is None:
                return False

        settings = {
            "org_id": org_id,
            "name": row[0],
            "slug": row[1],
            "plan": row[2],
            "status": row[3],
            "project_count": row[4],
            "warmed_at": datetime.now(timezone.utc).isoformat(),
        }

        key = _org_settings_key(org_id)
        return cache_set(key, settings, ttl=CACHE_TTL_DEFAULT)
    except Exception:
        return False


async def _warm_dashboard_overview(org_id: str, session_factory: Any) -> bool:
    """Warm dashboard overview cache for a single org."""
    from core.query_cache import _dashboard_overview_key

    try:
        async with session_factory() as session:
            # Overview stats
            stats_result = await session.execute(
                text(
                    "SELECT "
                    "COUNT(*) as total, "
                    "COUNT(CASE WHEN status NOT IN ('deleted', 'failed') THEN 1 END) as active, "
                    "COUNT(CASE WHEN status = 'building' THEN 1 END) as building "
                    "FROM projects WHERE org_id = :oid"
                ),
                {"oid": org_id},
            )
            stats_row = stats_result.fetchone()

            # Build counts this month
            builds_result = await session.execute(
                text(
                    "SELECT COUNT(*) "
                    "FROM agent_runs ar "
                    "JOIN projects p ON p.id = ar.project_id "
                    "WHERE p.org_id = :oid AND ar.created_at >= DATE_TRUNC('month', NOW())"
                ),
                {"oid": org_id},
            )
            builds = builds_result.scalar() or 0

            # Cost this month
            cost_result = await session.execute(
                text(
                    "SELECT COALESCE(SUM(amount), 0) "
                    "FROM billing_events be "
                    "JOIN projects p ON p.id = be.project_id "
                    "WHERE p.org_id = :oid AND be.created_at >= DATE_TRUNC('month', NOW())"
                ),
                {"oid": org_id},
            )
            cost = float(cost_result.scalar()) or 0.0

        data = {
            "org_id": org_id,
            "total_projects": stats_row[0] if stats_row else 0,
            "active_projects": stats_row[1] if stats_row else 0,
            "building_projects": stats_row[2] if stats_row else 0,
            "builds_this_month": builds,
            "cost_this_month": round(cost, 2),
            "warmed_at": datetime.now(timezone.utc).isoformat(),
        }

        key = _dashboard_overview_key(org_id)
        return cache_set(key, data, ttl=CACHE_TTL_DASHBOARD)
    except Exception:
        return False


async def _warm_templates() -> int:
    """Warm template catalog cache."""
    try:
        from core.template_engine import _TEMPLATES

        count = 0
        for tpl_name, tpl_data in _TEMPLATES.items():
            key = cache_key_raw("template", tpl_name)
            if cache_set(key, tpl_data, ttl=CACHE_TTL_DEFAULT):
                count += 1

        # Also cache the full catalog
        catalog_key = cache_key_raw("template", "catalog")
        cache_set(catalog_key, list(_TEMPLATES.keys()), ttl=CACHE_TTL_DEFAULT)

        return count
    except Exception:
        return 0


async def _warm_model_config() -> int:
    """Warm model configuration cache."""
    try:
        # Model config is embedded in main.py -- mirror it here
        models = [
            "phi4",
            "qwen3-coder-next",
            "codestral",
            "deepseek-coder:6.7b",
            "gemma4",
            "llama3:8b",
        ]

        module_library = {
            "saas": ["planner", "database", "backend", "frontend", "payments", "notifications", "qa", "deploy"],
            "mobile_app": ["planner", "backend", "database", "mobile_ui", "qa", "deploy"],
            "landing_page": ["planner", "frontend", "copywriting", "seo", "qa", "deploy"],
            "automation": ["planner", "workflow_engine", "backend", "notifications", "qa"],
            "default": ["planner", "backend", "frontend", "qa"],
        }

        model_recommend = {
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

        data = {
            "models": models,
            "module_library": module_library,
            "model_recommend": model_recommend,
            "warmed_at": datetime.now(timezone.utc).isoformat(),
        }

        key = cache_key_raw("model_config")
        return 1 if cache_set(key, data, ttl=CACHE_TTL_METRICS) else 0
    except Exception:
        return 0


# ============================================================================
# Scheduled refresh implementations
# ============================================================================


async def _refresh_dashboard(session_factory: Any) -> int:
    """Refresh dashboard caches for top orgs."""
    count = 0
    try:
        async with session_factory() as session:
            top_orgs = await _get_top_orgs(session, limit=CACHE_WARMER_TOP_ORGS)
        for org_id in top_orgs:
            if await _warm_dashboard_overview(org_id, session_factory):
                count += 1
    except Exception as exc:
        logger.warning("refresh_dashboard_error", error=str(exc))
    return count


async def _refresh_org_settings(session_factory: Any) -> int:
    """Refresh org settings caches."""
    count = 0
    try:
        async with session_factory() as session:
            org_ids = await _get_active_org_ids(session)
        for org_id in org_ids:
            if await _warm_org_settings(org_id, session_factory):
                count += 1
    except Exception as exc:
        logger.warning("refresh_org_settings_error", error=str(exc))
    return count


async def _refresh_templates() -> int:
    """Refresh template catalog cache."""
    return await _warm_templates()


async def _refresh_model_config() -> int:
    """Refresh model configuration cache."""
    return await _warm_model_config()
