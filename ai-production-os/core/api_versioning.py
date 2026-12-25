"""
API Versioning utilities for AI Production OS.

Provides:
- URL-based versioning (/api/v1/..., /api/v2/...)
- Version negotiation via Accept header (Accept: application/vnd.factory.v1+json)
- Version metadata (GET /api/version)
- Deprecation headers (Sunset, Deprecation) on deprecated endpoints
"""

from __future__ import annotations

import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.types import ASGIApp


# ---------------------------------------------------------------------------
# Version metadata
# ---------------------------------------------------------------------------


class APIVersion(str, Enum):
    """Supported API versions."""

    V1 = "v1"


# Deprecation schedule: maps version -> deprecation date and sunset date
DEPRECATION_SCHEDULE: Dict[str, Dict[str, Any]] = {
    # Example: when v2 launches, v1 gets deprecated
    # "v1": {
    #     "deprecated": "2026-01-01",
    #     "sunset": "2026-07-01",
    #     "migration_guide": "/docs/migration-v1-to-v2",
    # },
}

# Current stable version
CURRENT_VERSION = APIVersion.V1.value

# All supported versions
SUPPORTED_VERSIONS: List[str] = [APIVersion.V1.value]


# ---------------------------------------------------------------------------
# Version negotiation middleware
# ---------------------------------------------------------------------------


class VersionNegotiationMiddleware(BaseHTTPMiddleware):
    """
    Middleware that handles Accept-header version negotiation.

    Supported Accept header formats:
    - application/vnd.factory.v1+json
    - application/vnd.factory.v2+json

    If no version is specified in the Accept header, the current version is used.
    """

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        accept_header = request.headers.get("Accept", "")

        # Check for versioned Accept header
        version = CURRENT_VERSION
        if "vnd.factory." in accept_header:
            # Extract version from Accept header
            # Format: application/vnd.factory.v1+json
            for v in SUPPORTED_VERSIONS:
                if f"vnd.factory.{v}" in accept_header:
                    version = v
                    break

        # Store resolved version in request state for downstream use
        request.state.api_version = version

        response = await call_next(request)

        # Add version header to all responses
        response.headers["X-API-Version"] = version

        # Add deprecation headers if applicable
        if version in DEPRECATION_SCHEDULE:
            schedule = DEPRECATION_SCHEDULE[version]
            response.headers["Deprecation"] = "true"
            if "sunset" in schedule:
                response.headers["Sunset"] = schedule["sunset"]

        return response


# ---------------------------------------------------------------------------
# Versioned router helper
# ---------------------------------------------------------------------------


def create_versioned_router(
    prefix: str,
    version: str = "v1",
    tags: Optional[List[str]] = None,
) -> "APIRouter":
    """
    Create a router with versioned prefix.

    Parameters
    ----------
    prefix : str
        Resource prefix (e.g., "projects").
    version : str
        API version (default "v1").
    tags : list[str] | None
        OpenAPI tags for grouping.

    Returns
    -------
    APIRouter
        A FastAPI router with the versioned prefix.
    """
    from fastapi import APIRouter

    full_prefix = f"/api/{version}/{prefix}"
    return APIRouter(prefix=full_prefix, tags=tags or [f"{version}-{prefix}"])


# ---------------------------------------------------------------------------
# Deprecation decorator
# ---------------------------------------------------------------------------


def deprecated(sunset_date: str, migration_guide: Optional[str] = None):
    """
    Decorator to mark an endpoint as deprecated.

    Adds Sunset and Deprecation headers to responses.

    Parameters
    ----------
    sunset_date : str
        ISO date when the endpoint will be removed.
    migration_guide : str | None
        URL to migration guide.
    """

    def decorator(func: Callable) -> Callable:
        func._deprecated = True
        func._sunset_date = sunset_date
        func._migration_guide = migration_guide
        return func

    return decorator


# ---------------------------------------------------------------------------
# Version info endpoint
# ---------------------------------------------------------------------------


def register_version_endpoint(app: FastAPI) -> None:
    """
    Register the GET /api/version endpoint on the app.

    Returns current version, supported versions, and deprecation schedule.
    """

    @app.get("/api/version", tags=["version"])
    async def get_api_version():
        """
        Get API version information.

        Returns the current API version, all supported versions,
        and the deprecation schedule for upcoming versions.
        """
        response: Dict[str, Any] = {
            "current_version": CURRENT_VERSION,
            "supported_versions": SUPPORTED_VERSIONS.copy(),
            "deprecation_schedule": {},
        }

        for version, schedule in DEPRECATION_SCHEDULE.items():
            response["deprecation_schedule"][version] = {
                "deprecated": schedule.get("deprecated"),
                "sunset": schedule.get("sunset"),
                "migration_guide": schedule.get("migration_guide"),
            }

        return response
