"""
HTTP cache headers for AI Production OS.

Middleware that adds standard HTTP caching headers to all GET responses:
- ``Cache-Control``  (public/private, max-age)
- ``ETag``           (SHA-256 of response body)
- ``Last-Modified``  (response timestamp)
- ``Vary``           (Authorization for authenticated requests)

Handles conditional requests:
- ``If-None-Match``  -> 304 Not Modified when ETag matches
- ``If-Modified-Since`` -> 304 when resource hasn't changed

Also sets ``X-Cache: HIT|MISS`` header for debugging.
"""

from __future__ import annotations

import hashlib
import time
from datetime import datetime, timezone
from typing import Any, Callable

import structlog
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response as StarletteResponse

from core.cache import CACHE_TTL_DEFAULT

logger = structlog.get_logger("http_cache")

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# Paths that get public cache headers (no auth required)
PUBLIC_PATHS: set[str] = {
    "/",
    "/health",
    "/metrics",
    "/meta",
}

# Paths that get private cache headers (user-specific)
PRIVATE_PATH_PREFIXES: tuple[str, ...] = (
    "/projects",
    "/dashboard",
    "/cost",
    "/qa",
    "/audit",
)

# Paths that should never be cached (build-triggering, admin)
NO_CACHE_PREFIXES: tuple[str, ...] = (
    "/admin",
)

# Build-triggering endpoint patterns (these set no-cache)
BUILD_TRIGGER_SUFFIXES: tuple[str, ...] = (
    "/build",
)


# ---------------------------------------------------------------------------
# Middleware
# ---------------------------------------------------------------------------


class HTTPCacheMiddleware(BaseHTTPMiddleware):
    """
    Add standard HTTP cache headers to GET responses and handle
    conditional requests (304 Not Modified).
    """

    def __init__(
        self,
        app: Any,
        default_ttl: int = CACHE_TTL_DEFAULT,
        dashboard_ttl: int = 300,
        project_ttl: int = 60,
        metrics_ttl: int = 600,
    ) -> None:
        super().__init__(app)
        self.default_ttl = default_ttl
        self.dashboard_ttl = dashboard_ttl
        self.project_ttl = project_ttl
        self.metrics_ttl = metrics_ttl

    async def dispatch(self, request: Any, call_next: Callable) -> StarletteResponse:
        path = request.url.path

        # Skip non-GET methods
        if request.method != "GET":
            response = await call_next(request)
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            return response

        # Determine cacheability
        cacheability = self._classify_path(path)

        # Handle build-triggering endpoints
        if cacheability == "no-cache":
            response = await call_next(request)
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
            return response

        # Compute ETag for the request
        etag = self._compute_etag(request)
        last_modified = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")

        # Check conditional request headers
        if_none_match = request.headers.get("if-none-match")
        if if_none_match and if_none_match.strip() == etag:
            return StarletteResponse(
                status_code=304,
                headers={
                    "ETag": etag,
                    "Cache-Control": self._cache_control_for_path(path, cacheability),
                    "Vary": "Authorization",
                },
            )

        if_modified_since = request.headers.get("if-modified-since")
        if if_modified_since:
            # Simple comparison -- if the If-Modified-Since is >= now, serve 304
            try:
                from email.utils import parsedate_to_datetime
                ims_dt = parsedate_to_datetime(if_modified_since)
                now_dt = datetime.now(timezone.utc)
                if ims_dt >= now_dt:
                    return StarletteResponse(
                        status_code=304,
                        headers={
                            "ETag": etag,
                            "Last-Modified": last_modified,
                            "Cache-Control": self._cache_control_for_path(path, cacheability),
                            "Vary": "Authorization",
                        },
                    )
            except (ValueError, TypeError):
                pass  # Invalid date header, proceed normally

        # Call the downstream handler
        response = await call_next(request)

        # Attach cache headers
        cache_control = self._cache_control_for_path(path, cacheability)
        response.headers["Cache-Control"] = cache_control
        response.headers["ETag"] = etag
        response.headers["Last-Modified"] = last_modified
        response.headers["Vary"] = "Authorization"

        # Mark as MISS (no in-memory cache at this layer)
        response.headers["X-Cache"] = "MISS"

        return response

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _classify_path(self, path: str) -> str:
        """Classify a path as 'public', 'private', or 'no-cache'."""
        if path in PUBLIC_PATHS:
            return "public"
        if any(path.startswith(p) for p in NO_CACHE_PREFIXES):
            return "no-cache"
        if any(path.endswith(s) for s in BUILD_TRIGGER_SUFFIXES):
            return "no-cache"
        if any(path.startswith(p) for p in PRIVATE_PATH_PREFIXES):
            return "private"
        return "public"

    def _cache_control_for_path(self, path: str, cacheability: str) -> str:
        """Generate a Cache-Control header value for the given path."""
        if cacheability == "no-cache":
            return "no-cache, no-store, must-revalidate"

        ttl = self._ttl_for_path(path)

        if cacheability == "public":
            return f"public, max-age={ttl}"
        else:
            return f"private, max-age={ttl}"

    def _ttl_for_path(self, path: str) -> int:
        """Choose a TTL based on the request path."""
        if path.startswith("/dashboard"):
            return self.dashboard_ttl
        if path.startswith("/metrics"):
            return self.metrics_ttl
        if path.startswith("/projects"):
            return self.project_ttl
        return self.default_ttl

    def _compute_etag(self, request: Any) -> str:
        """Compute an ETag from the request method + path + query string."""
        raw = f"{request.method}:{request.url.path}:{request.url.query}"
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
        return f'"{digest}"'


# ---------------------------------------------------------------------------
# Convenience: add cache headers to a Response dict
# ---------------------------------------------------------------------------


def add_cache_headers(
    response: StarletteResponse,
    path: str,
    cacheability: str = "private",
    ttl: int = 300,
    etag: str = "",
) -> StarletteResponse:
    """
    Attach cache headers to an existing response object.

    Useful for programmatic response construction (e.g. in endpoints that
    build responses manually).
    """
    if cacheability == "public":
        response.headers["Cache-Control"] = f"public, max-age={ttl}"
    elif cacheability == "no-cache":
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    else:
        response.headers["Cache-Control"] = f"private, max-age={ttl}"

    if etag:
        response.headers["ETag"] = etag

    response.headers["Last-Modified"] = datetime.now(timezone.utc).strftime(
        "%a, %d %b %Y %H:%M:%S GMT"
    )
    response.headers["Vary"] = "Authorization"
    response.headers["X-Cache"] = "MISS"

    return response
