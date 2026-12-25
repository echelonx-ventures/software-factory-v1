"""
Database query cache for AI Production OS.

Caches frequent read queries (project lists, dashboards, org settings,
user profiles, QA reports) using the write-aside pattern with write
invalidation.

Key patterns:
- ``project:list:{org_id}:{status}:{page}``
- ``project:detail:{project_id}``
- ``dashboard:overview:{org_id}``
- ``org:settings:{org_id}``
- ``user:profile:{user_id}``
- ``qa:report:{project_id}``

Usage::

    from core.query_cache import (
        get_cached_project_list,
        cache_project_list_set,
        invalidate_project_cache,
    )

    # Read: check cache first, fall back to DB
    projects = await get_cached_project_list(org_id, status, page, fetch_fn)

    # Write: update DB then invalidate
    await invalidate_project_cache(org_id)
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from core.cache import (
    CACHE_TTL_DEFAULT,
    CACHE_TTL_DASHBOARD,
    CACHE_TTL_METRICS,
    CACHE_TTL_PROJECT_LIST,
    delete as cache_delete,
    get as cache_get,
    invalidate_pattern,
    multi_get,
    set as cache_set,
    cache_key_raw,
)

# ============================================================================
# Key pattern helpers
# ============================================================================


def _project_list_key(org_id: str, status: Optional[str], page: int) -> str:
    """Cache key for a paginated project list."""
    status = status or "all"
    return cache_key_raw("project:list", org_id, status, str(page))


def _project_detail_key(project_id: str) -> str:
    """Cache key for a single project detail."""
    return cache_key_raw("project:detail", project_id)


def _dashboard_overview_key(org_id: str) -> str:
    """Cache key for dashboard overview."""
    return cache_key_raw("dashboard:overview", org_id)


def _org_settings_key(org_id: str) -> str:
    """Cache key for org settings."""
    return cache_key_raw("org:settings", org_id)


def _user_profile_key(user_id: str) -> str:
    """Cache key for user profile."""
    return cache_key_raw("user:profile", user_id)


def _qa_report_key(project_id: str) -> str:
    """Cache key for QA report."""
    return cache_key_raw("qa:report", project_id)


def _cost_key(pattern: str) -> str:
    """Cache key for cost analytics."""
    return cache_key_raw("cost", pattern)


def _metrics_key(pattern: str) -> str:
    """Cache key for system metrics."""
    return cache_key_raw("metrics", pattern)


# ============================================================================
# Project list cache (write-aside + write-invalidate)
# ============================================================================


async def get_cached_project_list(
    org_id: str,
    status: Optional[str],
    page: int,
    fetch_fn: Callable,
    ttl: int = CACHE_TTL_PROJECT_LIST,
) -> List[Dict[str, Any]]:
    """
    Cache-aside for project lists.

    1. Check Redis for cached list.
    2. On miss, call *fetch_fn* (an async function returning List[dict]).
    3. Store result in Redis.
    4. Return the data.

    On cache failure, always falls through to the DB.
    """
    key = _project_list_key(org_id, status, page)
    cached = cache_get(key)
    if cached is not None:
        return cached

    # Cache miss -- fetch from DB
    data = await fetch_fn()

    # Store in cache (best effort)
    cache_set(key, data, ttl=ttl)

    return data


def cache_project_list_set(
    org_id: str,
    status: Optional[str],
    page: int,
    data: List[Dict[str, Any]],
    ttl: int = CACHE_TTL_PROJECT_LIST,
) -> bool:
    """Explicitly set a project list in the cache."""
    key = _project_list_key(org_id, status, page)
    return cache_set(key, data, ttl=ttl)


# ============================================================================
# Project detail cache
# ============================================================================


async def get_cached_project_detail(
    project_id: str,
    fetch_fn: Callable,
    ttl: int = CACHE_TTL_DEFAULT,
) -> Optional[Dict[str, Any]]:
    """Cache-aside for a single project detail."""
    key = _project_detail_key(project_id)
    cached = cache_get(key)
    if cached is not None:
        return cached

    data = await fetch_fn()
    if data is not None:
        cache_set(key, data, ttl=ttl)
    return data


def invalidate_project_detail(project_id: str) -> bool:
    """Invalidate a single project detail cache entry."""
    key = _project_detail_key(project_id)
    return cache_delete(key)


# ============================================================================
# Dashboard overview cache
# ============================================================================


async def get_cached_dashboard_overview(
    org_id: str,
    fetch_fn: Callable,
    ttl: int = CACHE_TTL_DASHBOARD,
) -> Dict[str, Any]:
    """Cache-aside for dashboard overview (TTL 5 min)."""
    key = _dashboard_overview_key(org_id)
    cached = cache_get(key)
    if cached is not None:
        return cached

    data = await fetch_fn()
    cache_set(key, data, ttl=ttl)
    return data


def invalidate_dashboard_overview(org_id: str) -> bool:
    """Invalidate dashboard overview for an org."""
    key = _dashboard_overview_key(org_id)
    return cache_delete(key)


# ============================================================================
# Org settings cache
# ============================================================================


async def get_cached_org_settings(
    org_id: str,
    fetch_fn: Callable,
    ttl: int = CACHE_TTL_DEFAULT,
) -> Optional[Dict[str, Any]]:
    """Cache-aside for org settings."""
    key = _org_settings_key(org_id)
    cached = cache_get(key)
    if cached is not None:
        return cached

    data = await fetch_fn()
    if data is not None:
        cache_set(key, data, ttl=ttl)
    return data


def invalidate_org_settings(org_id: str) -> bool:
    """Invalidate org settings cache."""
    key = _org_settings_key(org_id)
    return cache_delete(key)


# ============================================================================
# User profile cache
# ============================================================================


async def get_cached_user_profile(
    user_id: str,
    fetch_fn: Callable,
    ttl: int = CACHE_TTL_DEFAULT,
) -> Optional[Dict[str, Any]]:
    """Cache-aside for user profile."""
    key = _user_profile_key(user_id)
    cached = cache_get(key)
    if cached is not None:
        return cached

    data = await fetch_fn()
    if data is not None:
        cache_set(key, data, ttl=ttl)
    return data


def invalidate_user_profile(user_id: str) -> bool:
    """Invalidate user profile cache."""
    key = _user_profile_key(user_id)
    return cache_delete(key)


# ============================================================================
# QA report cache
# ============================================================================


async def get_cached_qa_report(
    project_id: str,
    fetch_fn: Callable,
    ttl: int = CACHE_TTL_DEFAULT,
) -> Optional[Dict[str, Any]]:
    """Cache-aside for QA report."""
    key = _qa_report_key(project_id)
    cached = cache_get(key)
    if cached is not None:
        return cached

    data = await fetch_fn()
    if data is not None:
        cache_set(key, data, ttl=ttl)
    return data


def invalidate_qa_report(project_id: str) -> bool:
    """Invalidate QA report cache for a project."""
    key = _qa_report_key(project_id)
    return cache_delete(key)


# ============================================================================
# Bulk invalidation helpers
# ============================================================================


def invalidate_project_cache(org_id: str) -> int:
    """
    Invalidate ALL cache entries related to an org's projects.

    Called after create/update/delete operations.
    """
    count = 0
    count += invalidate_pattern(f"project:list:{org_id}:*")
    count += invalidate_pattern(f"project:detail:*")  # All project details
    count += invalidate_pattern(f"dashboard:overview:{org_id}")
    return count


def invalidate_all_project_caches() -> int:
    """Invalidate all project-related caches across all orgs."""
    count = 0
    count += invalidate_pattern("project:list:*")
    count += invalidate_pattern("project:detail:*")
    count += invalidate_pattern("dashboard:overview:*")
    return count


def invalidate_dashboard_caches() -> int:
    """Invalidate all dashboard caches."""
    return invalidate_pattern("dashboard:overview:*")


def invalidate_cost_caches() -> int:
    """Invalidate all cost analytics caches."""
    return invalidate_pattern("cost:*")


def invalidate_qa_caches() -> int:
    """Invalidate all QA report caches."""
    return invalidate_pattern("qa:report:*")
