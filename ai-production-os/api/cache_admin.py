"""
Cache Administration API for AI Production OS.

Admin endpoints for monitoring and managing the Redis cache layer.

Routes:
- GET  /admin/cache/stats       - cache hit/miss/eviction statistics
- POST /admin/cache/invalidate  - invalidate cache by pattern
- POST /admin/cache/clear       - clear all cache
- GET  /admin/cache/keys        - list cached keys (with prefix filter)
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from core.rbac import require_platform_admin
from core.cache import (
    clear_all,
    list_keys,
    stats as cache_stats,
    invalidate_pattern,
    health_check,
)

router = APIRouter(
    prefix="/admin/cache",
    tags=["admin-cache"],
    dependencies=[Depends(require_platform_admin)],
)


# ---------------------------------------------------------------------------
# Response models
# ---------------------------------------------------------------------------


class CacheStatsResponse(BaseModel):
    hits: int
    misses: int
    sets: int
    deletes: int
    errors: int
    evictions: int
    hit_rate: float
    redis_memory_used: str
    redis_connected_clients: int
    redis_health: str


class CacheInvalidateRequest(BaseModel):
    pattern: str = Field(
        ...,
        description="Redis glob pattern for keys to invalidate",
        examples=["project:list:*", "dashboard:overview:*", "qa:*"],
    )


class CacheInvalidateResponse(BaseModel):
    pattern: str
    keys_invalidated: int
    status: str


class CacheClearResponse(BaseModel):
    status: str
    message: str


class CacheKeysResponse(BaseModel):
    prefix: str
    count: int
    keys: List[str]


# ---------------------------------------------------------------------------
# GET /admin/cache/stats
# ---------------------------------------------------------------------------


@router.get("/stats", response_model=CacheStatsResponse)
async def get_cache_stats() -> CacheStatsResponse:
    """
    Return cache hit/miss/eviction statistics and Redis server info.
    """
    stats = cache_stats()
    redis_healthy = "healthy" if health_check() else "unhealthy"

    return CacheStatsResponse(
        hits=stats.get("hits", 0),
        misses=stats.get("misses", 0),
        sets=stats.get("sets", 0),
        deletes=stats.get("deletes", 0),
        errors=stats.get("errors", 0),
        evictions=stats.get("evictions", 0),
        hit_rate=stats.get("hit_rate", 0.0),
        redis_memory_used=stats.get("redis_memory_used", "unavailable"),
        redis_connected_clients=stats.get("redis_connected_clients", 0),
        redis_health=redis_healthy,
    )


# ---------------------------------------------------------------------------
# POST /admin/cache/invalidate
# ---------------------------------------------------------------------------


@router.post("/invalidate", response_model=CacheInvalidateResponse)
async def invalidate_cache(
    request: CacheInvalidateRequest,
) -> CacheInvalidateResponse:
    """
    Invalidate cache keys matching a Redis glob-style pattern.

    Examples:
    - ``project:list:*``     - invalidate all project list caches
    - ``dashboard:overview:*`` - invalidate all dashboard caches
    - ``qa:report:*``        - invalidate all QA report caches
    """
    pattern = request.pattern

    # Safety: prevent accidental full-cache invalidation
    if pattern == "*":
        raise HTTPException(
            status_code=400,
            detail="Use POST /admin/cache/clear to flush all cache. Wildcard-only patterns are not accepted here.",
        )

    count = invalidate_pattern(pattern)

    return CacheInvalidateResponse(
        pattern=pattern,
        keys_invalidated=count,
        status="ok",
    )


# ---------------------------------------------------------------------------
# POST /admin/cache/clear
# ---------------------------------------------------------------------------


@router.post("/clear", response_model=CacheClearResponse)
async def clear_cache() -> CacheClearResponse:
    """
    Clear ALL cached data (scoped to this application's key namespace).

    This does NOT affect other applications sharing the Redis instance.
    """
    success = clear_all()

    if success:
        return CacheClearResponse(
            status="ok",
            message="All cache keys have been flushed.",
        )
    else:
        # Still returns 200 -- the operation completed (just found no keys)
        return CacheClearResponse(
            status="ok",
            message="Cache cleared (no keys found).",
        )


# ---------------------------------------------------------------------------
# GET /admin/cache/keys
# ---------------------------------------------------------------------------


@router.get("/keys", response_model=CacheKeysResponse)
async def list_cache_keys(
    prefix: str = Query(
        "",
        description="Filter keys by prefix (e.g. 'project:list' or 'dashboard')",
    ),
    limit: int = Query(
        500,
        ge=1,
        le=5000,
        description="Maximum number of keys to return",
    ),
) -> CacheKeysResponse:
    """
    List cached keys, optionally filtered by prefix.

    Useful for debugging and understanding what is currently cached.
    """
    keys = list_keys(prefix=prefix)

    # Apply limit
    truncated = keys[:limit]

    return CacheKeysResponse(
        prefix=prefix,
        count=len(truncated),
        keys=truncated,
    )
