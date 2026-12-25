"""
Billing middleware for FastAPI.

Tracks all API calls via middleware, records them to the billing_events table,
and enforces quota limits. Returns HTTP 429 when an org exceeds its quota.

Usage:
    from core.billing_middleware import BillingMiddleware
    app.add_middleware(BillingMiddleware)
"""

from __future__ import annotations

import json
import os
import time
import uuid
from typing import Optional

import structlog
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.types import ASGIApp

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_session_factory

logger = structlog.get_logger("billing")


class BillingMiddleware(BaseHTTPMiddleware):
    """
    ASGI middleware that:
    1. Records every API call to billing_events.
    2. Checks quota before allowing the request through.
    3. Returns 429 Too Many Requests when quota is exceeded.

    The org_id is expected in the request state (set by auth middleware)
    or extracted from the JWT claims.

    Set env ``BILLING_ENABLED=false`` to disable (useful for local dev).
    """

    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)
        self._enabled: bool = os.getenv("BILLING_ENABLED", "true").lower() != "false"
        self._skip_paths: set[str] = {
            "/metrics", "/health", "/", "/docs", "/openapi.json", "/redoc"
        }

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        if not self._enabled:
            return await call_next(request)

        # Skip health/metrics/docs endpoints
        if request.url.path in self._skip_paths:
            return await call_next(request)

        # Extract org_id from request state (set by auth/RBAC middleware)
        org_id: Optional[str] = getattr(request.state, "org_id", None)
        if org_id is None:
            # Try to get from user claims
            user = getattr(request.state, "user", None)
            if user and isinstance(user, dict):
                org_id = user.get("org_id")

        if org_id is None:
            # No org context -- skip billing but still process request
            return await call_next(request)

        session_factory = get_session_factory()

        # Check quota before processing
        async with session_factory() as session:
            try:
                result = await session.execute(
                    text(
                        "SELECT COUNT(*) FROM billing_events "
                        "WHERE org_id = :oid AND event_type = 'api_call' "
                        "AND created_at >= date_trunc('month', NOW())"
                    ),
                    {"oid": uuid.UUID(org_id)},
                )
                api_count = int(result.scalar()) or 0
            except Exception:
                api_count = 0

            # Determine plan and quota
            try:
                plan_result = await session.execute(
                    text("SELECT plan FROM organizations WHERE id = :oid"),
                    {"oid": uuid.UUID(org_id)},
                )
                plan_row = plan_result.fetchone()
                plan = plan_row[0].lower() if plan_row else "starter"
            except Exception:
                plan = "starter"

            # Quota limits
            from core.billing import TIER_QUOTAS

            tier_quota = TIER_QUOTAS.get(plan, TIER_QUOTAS["starter"])
            api_limit = tier_quota.get("api_requests")

            if api_limit is not None and api_count >= api_limit:
                return Response(
                    status_code=429,
                    content=json.dumps({
                        "detail": "API request quota exceeded for this billing period",
                        "used": api_count,
                        "limit": api_limit,
                        "plan": plan,
                    }),
                    media_type="application/json",
                    headers={
                        "Retry-After": "3600",
                        "X-RateLimit-Limit": str(api_limit),
                        "X-RateLimit-Remaining": "0",
                    },
                )

        # Process the request
        start = time.perf_counter()
        response = await call_next(request)
        duration_ms = int((time.perf_counter() - start) * 1000)

        # Record the API call
        async with session_factory() as session:
            try:
                event_id = str(uuid.uuid4())
                endpoint = f"{request.method} {request.url.path}"
                meta = json.dumps({
                    "endpoint": endpoint,
                    "duration_ms": duration_ms,
                    "status_code": response.status_code,
                })

                await session.execute(
                    text(
                        "INSERT INTO billing_events (id, org_id, event_type, amount, currency, meta) "
                        "VALUES (:id, :org_id, :event_type, 0, 'USD', :meta)"
                    ),
                    {
                        "id": uuid.UUID(event_id),
                        "org_id": uuid.UUID(org_id),
                        "event_type": "api_call",
                        "meta": meta,
                    },
                )
                await session.commit()
            except Exception as exc:
                logger.warning("billing_record_failed", error=str(exc))

        return response
