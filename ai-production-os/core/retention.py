"""
Data Retention Policies for AI Production OS.

Configurable retention periods for different resource types.
Automated cleanup of expired data.

Default retention periods:
- Audit logs: 7 years
- Billing records: 7 years
- Build artifacts: 90 days (configurable)
- QA reports: 1 year
- User sessions: 30 days after last activity
- Error logs: 90 days
- Data exports: 7 days
- Deletion requests: 1 year (after completion)

Usage:
    from core.retention import (
        cleanup_expired_data,
        get_retention_policy,
        set_retention_policy,
    )
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger("retention")

# ---------------------------------------------------------------------------
# Default retention periods (in days)
# ---------------------------------------------------------------------------

DEFAULT_RETENTION_DAYS: Dict[str, int] = {
    "audit_logs": 2555,  # 7 years
    "billing_records": 2555,  # 7 years
    "build_artifacts": 90,
    "qa_reports": 365,  # 1 year
    "user_sessions": 30,
    "error_logs": 90,
    "data_exports": 7,
    "deletion_requests": 365,  # 1 year after completion
}

# In-memory override store (persisted via DB in production)
_custom_retention: Dict[str, int] = {}


# ---------------------------------------------------------------------------
# Policy management
# ---------------------------------------------------------------------------


def get_retention_policy(resource_type: str) -> int:
    """
    Get the retention period (in days) for a resource type.

    Parameters
    ----------
    resource_type : str
        One of: audit_logs, billing_records, build_artifacts, qa_reports,
        user_sessions, error_logs, data_exports, deletion_requests.

    Returns
    -------
    int
        Retention period in days.
    """
    if resource_type in _custom_retention:
        return _custom_retention[resource_type]
    return DEFAULT_RETENTION_DAYS.get(resource_type, 365)  # Default 1 year


def set_retention_policy(resource_type: str, days: int) -> None:
    """
    Update the retention period for a resource type.

    Parameters
    ----------
    resource_type : str
    days : int
        New retention period in days. Must be positive.
    """
    if days < 0:
        raise ValueError("Retention days must be non-negative")
    _custom_retention[resource_type] = days
    logger.info(
        "retention_policy_updated",
        resource_type=resource_type,
        days=days,
    )


# ---------------------------------------------------------------------------
# Cleanup operations
# ---------------------------------------------------------------------------


async def cleanup_expired_data(
    session: AsyncSession,
) -> Dict[str, int]:
    """
    Clean up expired data across all resource types.

    This function should be called by a daily cron/scheduled job.
    It deletes/expunges data that has exceeded its retention period.

    Returns
    -------
    dict
        Counts of cleaned-up records per resource type.
    """
    now = datetime.now(timezone.utc)
    results: Dict[str, int] = {}

    # 1. Expired data export files (7 days after creation)
    export_cutoff = now - timedelta(days=get_retention_policy("data_exports"))
    result = await session.execute(
        text(
            "DELETE FROM data_export_requests "
            "WHERE expires_at < :cutoff RETURNING file_path"
        ),
        {"cutoff": export_cutoff},
    )
    expired_files = [row[0] for row in result.fetchall()]
    for file_path in expired_files:
        _cleanup_file(file_path)
    results["data_exports"] = len(expired_files)

    # 2. Expired sessions (30 days after last activity)
    session_cutoff = now - timedelta(days=get_retention_policy("user_sessions"))
    result = await session.execute(
        text("DELETE FROM sessions WHERE expires_at < :cutoff"),
        {"cutoff": session_cutoff},
    )
    results["user_sessions"] = result.rowcount or 0

    # 3. Expired build artifacts (90 days)
    artifact_cutoff = now - timedelta(days=get_retention_policy("build_artifacts"))
    result = await session.execute(
        text(
            "DELETE FROM artifacts WHERE created_at < :cutoff RETURNING file_path"
        ),
        {"cutoff": artifact_cutoff},
    )
    artifact_files = [row[0] for row in result.fetchall()]
    for file_path in artifact_files:
        _cleanup_file(file_path)
    results["build_artifacts"] = len(artifact_files)

    # 4. Expired QA reports (1 year)
    qa_cutoff = now - timedelta(days=get_retention_policy("qa_reports"))
    result = await session.execute(
        text("DELETE FROM qa_reports WHERE created_at < :cutoff"),
        {"cutoff": qa_cutoff},
    )
    results["qa_reports"] = result.rowcount or 0

    # 5. Expired audit logs (7 years - usually legal, but configurable)
    audit_cutoff = now - timedelta(days=get_retention_policy("audit_logs"))
    result = await session.execute(
        text("DELETE FROM audit_logs WHERE created_at < :cutoff"),
        {"cutoff": audit_cutoff},
    )
    results["audit_logs"] = result.rowcount or 0

    # 6. Expired error logs (90 days) - from billing_events error meta
    error_cutoff = now - timedelta(days=get_retention_policy("error_logs"))
    result = await session.execute(
        text(
            "DELETE FROM billing_events "
            "WHERE created_at < :cutoff "
            "AND meta->>'status_code' IN ('500', '502', '503', '504')"
        ),
        {"cutoff": error_cutoff},
    )
    results["error_logs"] = result.rowcount or 0

    # 7. Completed/failed deletion requests older than retention
    deletion_cutoff = now - timedelta(days=get_retention_policy("deletion_requests"))
    result = await session.execute(
        text(
            "DELETE FROM deletion_requests "
            "WHERE status IN ('completed', 'failed') AND completed_at < :cutoff"
        ),
        {"cutoff": deletion_cutoff},
    )
    results["deletion_requests"] = result.rowcount or 0

    # 8. Expired refresh tokens
    token_cutoff = now - timedelta(days=90)  # Hard limit for refresh tokens
    result = await session.execute(
        text(
            "DELETE FROM refresh_tokens "
            "WHERE expires_at < :cutoff OR revoked = TRUE"
        ),
        {"cutoff": token_cutoff},
    )
    results["refresh_tokens"] = result.rowcount or 0

    await session.commit()

    logger.info(
        "cleanup_expired_data_complete",
        results=results,
        timestamp=now.isoformat(),
    )
    return results


# ---------------------------------------------------------------------------
# File cleanup helper
# ---------------------------------------------------------------------------


def _cleanup_file(file_path: Optional[str]) -> None:
    """
    Remove a file from the filesystem.

    Parameters
    ----------
    file_path : str | None
        Path to the file to delete.
    """
    if not file_path:
        return
    try:
        import os
        if os.path.exists(file_path):
            os.remove(file_path)
            logger.info("file_cleaned_up", file_path=file_path)
    except OSError as exc:
        logger.warning(
            "file_cleanup_failed", file_path=file_path, error=str(exc)
        )


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------


async def get_retention_report(session: AsyncSession) -> Dict[str, Any]:
    """
    Get a report of retention status across all resource types.

    Returns a dict with current record counts and upcoming expirations.
    """
    now = datetime.now(timezone.utc)
    next_24h = now + timedelta(hours=24)

    report: Dict[str, Any] = {
        "policies": {
            rt: {
                "retention_days": get_retention_policy(rt),
                "effective_cutoff": (
                    now - timedelta(days=get_retention_policy(rt))
                ).isoformat(),
            }
            for rt in DEFAULT_RETENTION_DAYS
        },
        "expiring_in_24h": {},
        "total_records": {},
    }

    # Count records expiring in the next 24 hours
    queries = {
        "data_exports": (
            "SELECT COUNT(*) FROM data_export_requests "
            "WHERE expires_at BETWEEN :now AND :next"
        ),
        "user_sessions": (
            "SELECT COUNT(*) FROM sessions "
            "WHERE expires_at BETWEEN :now AND :next"
        ),
        "build_artifacts": (
            "SELECT COUNT(*) FROM artifacts "
            "WHERE created_at < :next_cutoff"
        ),
        "refresh_tokens": (
            "SELECT COUNT(*) FROM refresh_tokens "
            "WHERE expires_at BETWEEN :now AND :next"
        ),
    }

    for name, query in queries.items():
        result = await session.execute(
            text(query), {"now": now, "next": next_24h, "next_cutoff": next_24h}
        )
        report["expiring_in_24h"][name] = result.scalar() or 0

    # Total record counts
    count_queries = {
        "audit_logs": "SELECT COUNT(*) FROM audit_logs",
        "billing_records": "SELECT COUNT(*) FROM billing_events",
        "build_artifacts": "SELECT COUNT(*) FROM artifacts",
        "qa_reports": "SELECT COUNT(*) FROM qa_reports",
        "user_sessions": "SELECT COUNT(*) FROM sessions",
        "data_exports": "SELECT COUNT(*) FROM data_export_requests",
        "deletion_requests": "SELECT COUNT(*) FROM deletion_requests",
    }

    for name, query in count_queries.items():
        result = await session.execute(text(query))
        report["total_records"][name] = result.scalar() or 0

    return report
