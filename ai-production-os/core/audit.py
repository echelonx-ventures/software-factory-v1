"""
Audit logging for AI Production OS.

Provides:
- AuditLogger: High-level API for recording create/update/delete actions
- AuditMiddleware: FastAPI middleware that auto-logs all mutating requests
- Query functions for audit log retrieval
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response, JSONResponse

from .repositories import AuditRepository


class AuditLogger:
    """
    High-level audit logging facade.

    Usage:
        logger = AuditLogger(session)
        await logger.log_action(
            action="create",
            resource_type="project",
            resource_id=project_id,
            org_id=org_id,
            user_id=user_id,
            details={"name": project_name},
        )
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self._repo = AuditRepository(session)

    async def log_action(
        self,
        action: str,
        resource_type: str,
        org_id: Optional[str] = None,
        user_id: Optional[str] = None,
        resource_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        """
        Record an audit entry for any create/update/delete action.

        Args:
            action: The action performed (e.g. "create", "update", "delete")
            resource_type: The type of resource (e.g. "project", "task", "user")
            org_id: The organization the action belongs to
            user_id: The user who performed the action
            resource_id: The ID of the resource that was affected
            details: Additional context as a JSON-serializable dict
        """
        await self._repo.log(
            action=action,
            resource_type=resource_type,
            org_id=org_id,
            user_id=user_id,
            resource_id=resource_id,
            details=details,
        )

    async def log_create(
        self,
        resource_type: str,
        resource_id: str,
        org_id: Optional[str] = None,
        user_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Shorthand for recording a create action."""
        await self.log_action(
            action="create",
            resource_type=resource_type,
            resource_id=resource_id,
            org_id=org_id,
            user_id=user_id,
            details=details,
        )

    async def log_update(
        self,
        resource_type: str,
        resource_id: str,
        org_id: Optional[str] = None,
        user_id: Optional[str] = None,
        changes: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Shorthand for recording an update action."""
        await self.log_action(
            action="update",
            resource_type=resource_type,
            resource_id=resource_id,
            org_id=org_id,
            user_id=user_id,
            details=changes,
        )

    async def log_delete(
        self,
        resource_type: str,
        resource_id: str,
        org_id: Optional[str] = None,
        user_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Shorthand for recording a delete action."""
        await self.log_action(
            action="delete",
            resource_type=resource_type,
            resource_id=resource_id,
            org_id=org_id,
            user_id=user_id,
            details=details,
        )

    async def list_recent(
        self,
        org_id: Optional[str] = None,
        user_id: Optional[str] = None,
        resource_type: Optional[str] = None,
        limit: int = 50,
    ) -> list:
        """Retrieve recent audit entries."""
        return await self._repo.list_entries(
            org_id=org_id,
            user_id=user_id,
            resource_type=resource_type,
            limit=limit,
        )


# ============================================================================
# Audit Query Functions (standalone, for API endpoints)
# ============================================================================

async def log_action(
    session: AsyncSession,
    org_id: str,
    user_id: str,
    action: str,
    resource_type: str,
    resource_id: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Record an audit action directly. Returns the audit log entry ID.

    Args:
        session: Async database session
        org_id: Organization ID
        user_id: User ID
        action: Action performed (e.g. "create", "update", "delete")
        resource_type: Type of resource
        resource_id: Optional resource ID
        details: Optional details dict
    """
    import uuid
    from sqlalchemy import text as sql_text

    entry_id = str(uuid.uuid4())
    await session.execute(
        sql_text(
            "INSERT INTO audit_logs (id, org_id, user_id, action, resource_type, resource_id, details) "
            "VALUES (:id, :org_id, :user_id, :action, :resource_type, :resource_id, :details)"
        ),
        {
            "id": entry_id,
            "org_id": org_id,
            "user_id": user_id,
            "action": action,
            "resource_type": resource_type,
            "resource_id": resource_id,
            "details": json.dumps(details or {}),
        },
    )
    return entry_id


async def get_audit_log(
    session: AsyncSession,
    org_id: Optional[str] = None,
    user_id: Optional[str] = None,
    action_type: Optional[str] = None,
    resource_type: Optional[str] = None,
    resource_id: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> Dict[str, Any]:
    """
    Query the audit log with filters.

    Args:
        session: Async database session
        org_id: Filter by organization
        user_id: Filter by user
        action_type: Filter by action type
        resource_type: Filter by resource type
        resource_id: Filter by resource ID
        date_from: ISO date string for start of range
        date_to: ISO date string for end of range
        limit: Max results
        offset: Pagination offset
    """
    conditions = []
    params: Dict[str, Any] = {"limit": limit, "offset": offset}

    if org_id:
        conditions.append("org_id = :org_id")
        params["org_id"] = org_id
    if user_id:
        conditions.append("user_id = :user_id")
        params["user_id"] = user_id
    if action_type:
        conditions.append("action = :action_type")
        params["action_type"] = action_type
    if resource_type:
        conditions.append("resource_type = :resource_type")
        params["resource_type"] = resource_type
    if resource_id:
        conditions.append("resource_id = :resource_id")
        params["resource_id"] = resource_id
    if date_from:
        conditions.append("created_at >= :date_from")
        params["date_from"] = date_from
    if date_to:
        conditions.append("created_at <= :date_to")
        params["date_to"] = date_to

    where_clause = " AND ".join(conditions) if conditions else "TRUE"

    # Count total
    count_query = f"SELECT COUNT(*) FROM audit_logs WHERE {where_clause}"
    count_result = await session.execute(text(count_query), params)
    total = count_result.scalar() or 0

    # Fetch rows
    fetch_query = (
        f"SELECT id, org_id, user_id, action, resource_type, resource_id, details, created_at "
        f"FROM audit_logs WHERE {where_clause} "
        f"ORDER BY created_at DESC LIMIT :limit OFFSET :offset"
    )
    result = await session.execute(text(fetch_query), params)
    rows = result.fetchall()

    entries = []
    for row in rows:
        entries.append({
            "id": str(row[0]),
            "org_id": str(row[1]) if row[1] else None,
            "user_id": str(row[2]) if row[2] else None,
            "action": row[3],
            "resource_type": row[4],
            "resource_id": str(row[5]) if row[5] else None,
            "details": row[6],
            "created_at": str(row[6]),
        })

    return {
        "entries": entries,
        "total": total,
        "limit": limit,
        "offset": offset,
    }


async def get_user_actions(
    session: AsyncSession,
    user_id: str,
    limit: int = 50,
) -> List[Dict[str, Any]]:
    """Get all actions by a specific user."""
    result = await session.execute(
        text(
            "SELECT id, org_id, action, resource_type, resource_id, details, created_at "
            "FROM audit_logs WHERE user_id = :uid ORDER BY created_at DESC LIMIT :lim"
        ),
        {"uid": user_id, "lim": limit},
    )
    rows = result.fetchall()
    return [
        {
            "id": str(row[0]),
            "org_id": str(row[1]) if row[1] else None,
            "action": row[2],
            "resource_type": row[3],
            "resource_id": str(row[4]) if row[4] else None,
            "details": row[5],
            "created_at": str(row[6]),
        }
        for row in rows
    ]


async def get_resource_history(
    session: AsyncSession,
    resource_type: str,
    resource_id: str,
    limit: int = 50,
) -> List[Dict[str, Any]]:
    """Get all changes to a specific resource."""
    result = await session.execute(
        text(
            "SELECT id, org_id, user_id, action, details, created_at "
            "FROM audit_logs WHERE resource_type = :rtype AND resource_id = :rid "
            "ORDER BY created_at DESC LIMIT :lim"
        ),
        {"rtype": resource_type, "rid": resource_id, "lim": limit},
    )
    rows = result.fetchall()
    return [
        {
            "id": str(row[0]),
            "org_id": str(row[1]) if row[1] else None,
            "user_id": str(row[2]) if row[2] else None,
            "action": row[3],
            "details": row[4],
            "created_at": str(row[5]),
        }
        for row in rows
    ]


# ============================================================================
# Auto-logging Middleware
# ============================================================================

# Mutating HTTP methods that should be audited
MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

# Paths to exclude from audit logging
EXCLUDED_PATHS = {"/health", "/metrics", "/docs", "/openapi.json", "/redoc"}


class AuditMiddleware(BaseHTTPMiddleware):
    """
    FastAPI middleware that auto-logs all mutating (POST/PUT/PATCH/DELETE) requests
    to the audit_logs table.

    Usage:
        app.add_middleware(AuditMiddleware)
    """

    async def dispatch(self, request: Request, call_next) -> Response:
        # Skip non-mutating methods and excluded paths
        if request.method not in MUTATING_METHODS:
            return await call_next(request)

        if any(request.url.path.startswith(excluded) for excluded in EXCLUDED_PATHS):
            return await call_next(request)

        start_time = time.time()

        # Extract user info from headers (set by auth middleware)
        user_id = request.headers.get("X-User-Id", "anonymous")
        org_id = request.headers.get("X-Org-Id", "default")

        # Determine action from HTTP method
        action_map = {
            "POST": "create",
            "PUT": "update",
            "PATCH": "update",
            "DELETE": "delete",
        }
        action = action_map.get(request.method, "modify")

        # Determine resource type from URL path
        path_parts = request.url.path.strip("/").split("/")
        resource_type = path_parts[0] if path_parts else "unknown"
        resource_id = path_parts[1] if len(path_parts) > 1 else None

        # Try to read request body for details
        body_details = {}
        try:
            body_bytes = await request.body()
            if body_bytes:
                body_details = json.loads(body_bytes)
                # Mask sensitive fields
                for key in ("password", "password_hash", "token", "secret", "api_key"):
                    if key in body_details:
                        body_details[key] = "***redacted***"
        except Exception:
            pass

        # Call the actual handler
        response = await call_next(request)

        duration_ms = round((time.time() - start_time) * 1000, 2)

        # Log to database if we have a session available
        # The session is obtained from the request state (set by dependency)
        try:
            db_session = getattr(request.state, "db_session", None)
            if db_session is not None:
                await log_action(
                    session=db_session,
                    org_id=org_id,
                    user_id=user_id,
                    action=action,
                    resource_type=resource_type,
                    resource_id=resource_id,
                    details={
                        "method": request.method,
                        "path": request.url.path,
                        "status_code": response.status_code,
                        "duration_ms": duration_ms,
                        "body": body_details,
                    },
                )
        except Exception:
            # Never let audit failures affect the request
            pass

        return response
