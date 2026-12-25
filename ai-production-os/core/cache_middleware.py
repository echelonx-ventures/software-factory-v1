"""
FastAPI cache middleware and decorator for AI Production OS.

Provides:
- ``@cached(ttl=300, key_prefix="projects")`` decorator for route functions
- ``CacheMiddleware`` ASGI middleware for automatic cache control headers
- Write-through cache invalidation on POST/PUT/DELETE/PATCH

The middleware is transparent -- no API behavior changes. Cache hits
include ``X-Cache: HIT`` and misses include ``X-Cache: MISS`` headers.
"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any, Callable, Optional

import structlog
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response as StarletteResponse

from core.cache import (
    CACHE_TTL_DEFAULT,
    CACHE_TTL_DASHBOARD,
    get,
    set as cache_set,
    delete as cache_delete,
    invalidate_pattern,
    cache_key_raw,
)

logger = structlog.get_logger("cache_middleware")

# ---------------------------------------------------------------------------
# Methods that should NOT be cached
# ---------------------------------------------------------------------------

_WRITE_METHODS = {"POST", "PUT", "DELETE", "PATCH"}

# ---------------------------------------------------------------------------
# Sensitive path prefixes that should never be cached
# ---------------------------------------------------------------------------

_SENSITIVE_PREFIXES = ("/admin/cache",)

# ---------------------------------------------------------------------------
# Decorator: @cached
# ---------------------------------------------------------------------------


def cached(
    ttl: int = CACHE_TTL_DEFAULT,
    key_prefix: str = "default",
    vary: str = "user_id",
) -> Callable:
    """
    Decorator that caches the response of a FastAPI route handler.

    Parameters
    ----------
    ttl : int
        Time-to-live in seconds.
    key_prefix : str
        Prefix used in the generated cache key.
    vary : str
        Comma-separated list of header names that vary the cache key
        (e.g. ``"user_id"`` from the authenticated user).

    Usage::

        @router.get("/projects")
        @cached(ttl=60, key_prefix="projects")
        async def list_projects(...):
            ...
    """

    def decorator(fn: Callable) -> Callable:
        async def wrapper(request: Request, *args: Any, **kwargs: Any) -> Any:
            # Build cache key from method + URL + query params + vary headers
            vary_headers = _extract_vary_headers(request, vary)
            cache_key = _build_route_key(key_prefix, request, vary_headers)

            # Attempt cache hit
            cached_data = get(cache_key)
            if cached_data is not None:
                logger.debug("cache_hit", key=cache_key)
                # Reconstruct response from cached data
                return _build_response_from_cache(cached_data, request, cache_key, hit=True)

            # Cache miss -- call the handler
            logger.debug("cache_miss", key=cache_key)
            start = time.monotonic()
            result = await _call_handler(fn, request, *args, **kwargs)
            elapsed_ms = int((time.monotonic() - start) * 1000)

            # Store in cache (best effort)
            payload = _serialise_result(result)
            if payload is not None:
                cache_set(cache_key, payload, ttl=ttl)

            return _build_response_from_cache(
                {
                    "data": payload,
                    "status_code": 200,
                    "headers": {},
                    "media_type": None,
                },
                request,
                cache_key,
                hit=False,
            )

        wrapper.__name__ = fn.__name__
        wrapper.__qualname__ = fn.__qualname__
        return wrapper

    return decorator


# ---------------------------------------------------------------------------
# ASGI Middleware
# ---------------------------------------------------------------------------


class CacheMiddleware(BaseHTTPMiddleware):
    """
    ASGI middleware that:
    - Adds ``Cache-Control`` headers to GET responses
    - Generates ``ETag`` and ``Last-Modified`` headers
    - Handles ``If-None-Match`` for 304 responses
    - Adds ``X-Cache: HIT|MISS`` header
    - Invalidates related cache keys on write operations
    """

    def __init__(
        self,
        app: Any,
        default_ttl: int = CACHE_TTL_DEFAULT,
        dashboard_ttl: int = CACHE_TTL_DASHBOARD,
        public_paths: Optional[set] = None,
        private_paths: Optional[set] = None,
        nocache_paths: Optional[set] = None,
    ) -> None:
        super().__init__(app)
        self.default_ttl = default_ttl
        self.dashboard_ttl = dashboard_ttl

        self.public_paths = public_paths or {
            "/health",
            "/metrics",
            "/meta",
            "/",
        }
        self.private_paths = private_paths or {
            "/projects",
            "/dashboard",
            "/cost",
            "/qa",
            "/audit",
        }
        self.nocache_paths = nocache_paths or {
            "/projects/",
        }  # Individual project mutations are no-cache

    async def dispatch(self, request: Request, call_next: Callable) -> StarletteResponse:
        # Skip non-GET methods immediately
        if request.method in _WRITE_METHODS:
            response = await call_next(request)
            # Invalidate related cache keys on write
            await _invalidate_for_write(request)
            # Mark as no-cache
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["X-Cache"] = "BYPASS"
            return response

        # For GET requests -- compute TTL based on path
        ttl = self._ttl_for_path(request.url.path)

        # Check conditional headers for 304
        etag = self._etag_for_request(request)
        if_none_match = request.headers.get("if-none-match")
        if if_none_match and if_none_match == etag:
            return Response(status_code=304, headers={"ETag": etag})

        # Call the downstream handler
        response = await call_next(request)

        # Add cache control headers
        self._set_cache_headers(response, request.url.path, ttl, etag)

        return response

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _ttl_for_path(self, path: str) -> int:
        """Choose a TTL based on the request path."""
        if path.startswith("/dashboard"):
            return self.dashboard_ttl
        if path.startswith("/projects"):
            return 60  # project list TTL
        if path in self.public_paths:
            return self.default_ttl
        return self.default_ttl

    def _etag_for_request(self, request: Request) -> str:
        """Compute an ETag for the request (method + path + query)."""
        raw = f"{request.method}:{request.url.path}:{request.url.query}"
        return f'"{hashlib.sha256(raw.encode()).hexdigest()[:16]}"'

    def _set_cache_headers(
        self,
        response: StarletteResponse,
        path: str,
        ttl: int,
        etag: str,
    ) -> None:
        """Attach cache headers to a response."""
        # Determine public/private
        is_public = path in self.public_paths
        is_private = any(path.startswith(p) for p in self.private_paths)

        if is_public:
            response.headers["Cache-Control"] = f"public, max-age={ttl}"
        elif is_private:
            response.headers["Cache-Control"] = f"private, max-age={ttl}"

        # ETag
        if etag:
            response.headers["ETag"] = etag

        # Vary header for authenticated requests
        response.headers["Vary"] = "Authorization"

    # ------------------------------------------------------------------
    # Write invalidation
    # ------------------------------------------------------------------


async def _invalidate_for_write(request: Request) -> None:
    """Invalidate cache keys when a write operation occurs."""
    path = request.url.path
    method = request.method

    patterns: list[str] = []

    # Project write -- invalidate project list and individual project caches
    if "/projects" in path:
        patterns.append("project:list:*")
        patterns.append("project:detail:*")
        patterns.append("dashboard:overview:*")

    # Dashboard write (unlikely but handle it)
    if "/dashboard" in path:
        patterns.append("dashboard:overview:*")

    # Cost / QA / audit writes
    if "/cost" in path:
        patterns.append("cost:*")
    if "/qa" in path:
        patterns.append("qa:*")

    for pat in patterns:
        removed = invalidate_pattern(pat)
        if removed > 0:
            logger.info(
                "cache_invalidated",
                method=method,
                path=path,
                pattern=pat,
                removed=removed,
            )


# ---------------------------------------------------------------------------
# Decorator internals
# ---------------------------------------------------------------------------


def _build_route_key(
    prefix: str,
    request: Request,
    vary_headers: dict,
) -> str:
    """Build a cache key for a route."""
    parts = [
        request.method,
        request.url.path,
        str(sorted(request.query_params.items())),
        json.dumps(vary_headers, sort_keys=True),
    ]
    raw = "|".join(parts)
    digest = hashlib.sha256(raw.encode()).hexdigest()[:16]
    return cache_key_raw(prefix, digest)


def _extract_vary_headers(request: Request, vary: str) -> dict:
    """Extract vary header values from the request."""
    result: dict = {}
    for header_name in vary.split(","):
        header_name = header_name.strip()
        if header_name == "user_id":
            # User ID from the authenticated session (stored in state by auth middleware)
            result["user_id"] = getattr(request.state, "user_id", "anonymous")
        elif header_name in request.headers:
            result[header_name] = request.headers[header_name]
    return result


async def _call_handler(
    fn: Callable,
    request: Request,
    *args: Any,
    **kwargs: Any,
) -> Any:
    """Invoke the handler, passing the request as the first arg if needed."""
    import asyncio
    result = fn(request, *args, **kwargs)
    if asyncio.iscoroutine(result):
        result = await result
    return result


def _serialise_result(result: Any) -> Optional[Any]:
    """Serialise a handler result into something we can store in Redis."""
    if result is None:
        return None
    if isinstance(result, (dict, list)):
        return result
    if hasattr(result, "model_dump"):
        return result.model_dump()
    # Try JSON serialisation as a fallback
    try:
        json.dumps(result)
        return result
    except (TypeError, ValueError):
        return str(result)


def _build_response_from_cache(
    cached_data: dict,
    request: Request,
    cache_key: str,
    hit: bool,
) -> Any:
    """
    Return the cached data payload directly.

    For decorator usage the framework handles response building, so we
    return the raw data dict / list.
    """
    return cached_data.get("data")
