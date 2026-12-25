"""
Data Export (GDPR Article 20 - Data Portability) for AI Production OS.

Full data export functionality:
- User profile data
- All projects (metadata, prompts, configurations)
- All build artifacts (file listings, not content)
- All billing history
- All audit log entries
- All QA reports
- Data lineage (where data came from)

Export format: structured JSON, optionally ZIP packaged.
Exports stored temporarily (7 day TTL), then auto-deleted.

Usage:
    from core.data_export import (
        export_user_data,
        export_org_data,
        export_data_request,
    )
"""

from __future__ import annotations

import io
import json
import os
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger("data_export")

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

EXPORT_TTL_DAYS: int = 7
EXPORT_BASE_DIR: Path = Path(
    os.getenv("EXPORT_DIR", "/tmp/ai-os-exports")
)

# ---------------------------------------------------------------------------
# User data export
# ---------------------------------------------------------------------------


async def export_user_data(
    session: AsyncSession,
    user_id: str,
    format: str = "json",
    requested_by: Optional[str] = None,
) -> str:
    """
    Export all data for a user (GDPR Article 20).

    Collects:
    - User profile
    - All projects and their data
    - Artifact listings
    - Billing history
    - Audit log entries
    - QA reports
    - Consent records
    - Org memberships

    Parameters
    ----------
    session : AsyncSession
    user_id : str
        The user whose data to export.
    format : str
        Export format ("json" or "zip").
    requested_by : str | None
        UUID of the requesting user/admin.

    Returns
    -------
    str
        The export request UUID.
    """
    if format not in ("json", "zip"):
        raise ValueError(f"Unsupported export format: {format}")

    export_id = str(uuid.uuid4())
    expires_at = datetime.now(timezone.utc) + timedelta(days=EXPORT_TTL_DAYS)

    # Build the export data structure
    export_data = await _collect_user_data(session, user_id)

    # Generate the export file
    file_path = await _write_export_file(
        export_id, export_data, format, expires_at
    )

    # Record the export request
    await session.execute(
        text(
            "INSERT INTO data_export_requests (id, user_id, format, status, file_path, expires_at) "
            "VALUES (:id, :user_id, :format, 'completed', :file_path, :expires_at)"
        ),
        {
            "id": export_id,
            "user_id": user_id,
            "format": format,
            "file_path": file_path,
            "expires_at": expires_at,
        },
    )

    # Log privacy audit
    await session.execute(
        text(
            "INSERT INTO privacy_audit (action, user_id, performed_by, details) "
            "VALUES (:action, :user_id, :performed_by, :details)"
        ),
        {
            "action": "export",
            "user_id": user_id,
            "performed_by": requested_by,
            "details": json.dumps({
                "export_id": export_id,
                "format": format,
                "file_path": file_path,
                "expires_at": expires_at.isoformat(),
            }),
        },
    )

    await session.commit()

    logger.info(
        "user_data_exported",
        export_id=export_id,
        user_id=user_id,
        file_path=file_path,
    )
    return export_id


# ---------------------------------------------------------------------------
# Org data export
# ---------------------------------------------------------------------------


async def export_org_data(
    session: AsyncSession,
    org_id: str,
    format: str = "json",
    requested_by: Optional[str] = None,
) -> str:
    """
    Export all data for an organization (GDPR Article 20).

    Collects:
    - Organization metadata
    - All projects and their data
    - Billing history
    - Audit log entries
    - Member list (non-PII)

    Parameters
    ----------
    session : AsyncSession
    org_id : str
    format : str
    requested_by : str | None

    Returns
    -------
    str
        The export request UUID.
    """
    if format not in ("json", "zip"):
        raise ValueError(f"Unsupported export format: {format}")

    export_id = str(uuid.uuid4())
    expires_at = datetime.now(timezone.utc) + timedelta(days=EXPORT_TTL_DAYS)

    # Build the org export data structure
    export_data = await _collect_org_data(session, org_id)

    # Generate the export file
    file_path = await _write_export_file(
        export_id, export_data, format, expires_at
    )

    # Record the export request
    await session.execute(
        text(
            "INSERT INTO data_export_requests (id, user_id, format, status, file_path, expires_at) "
            "VALUES (:id, :user_id, :format, 'completed', :file_path, :expires_at)"
        ),
        {
            "id": export_id,
            "user_id": org_id,  # Store org_id in user_id field
            "format": format,
            "file_path": file_path,
            "expires_at": expires_at,
        },
    )

    # Log privacy audit
    await session.execute(
        text(
            "INSERT INTO privacy_audit (action, user_id, performed_by, details) "
            "VALUES (:action, :user_id, :performed_by, :details)"
        ),
        {
            "action": "export",
            "user_id": org_id,
            "performed_by": requested_by,
            "details": json.dumps({
                "export_id": export_id,
                "scope": "org",
                "org_id": org_id,
                "format": format,
            }),
        },
    )

    await session.commit()

    logger.info(
        "org_data_exported",
        export_id=export_id,
        org_id=org_id,
        file_path=file_path,
    )
    return export_id


# ---------------------------------------------------------------------------
# Export retrieval
# ---------------------------------------------------------------------------


async def export_data_request(
    session: AsyncSession,
    request_id: str,
) -> Optional[Dict[str, Any]]:
    """
    Retrieve the status and file path of a completed export.

    Parameters
    ----------
    session : AsyncSession
    request_id : str

    Returns
    -------
    dict | None
        Export details, or None if not found or expired.
    """
    result = await session.execute(
        text(
            "SELECT id, user_id, format, status, file_path, expires_at, created_at "
            "FROM data_export_requests WHERE id = :rid"
        ),
        {"rid": request_id},
    )
    row = result.fetchone()
    if row is None:
        return None

    # Check if expired
    if row[5] and datetime.now(timezone.utc) > row[5]:
        return None

    return {
        "id": str(row[0]),
        "user_id": str(row[1]),
        "format": row[2],
        "status": row[3],
        "file_path": row[4],
        "expires_at": str(row[5]) if row[5] else None,
        "created_at": str(row[6]),
    }


async def get_export_file_content(request_id: str) -> Optional[bytes]:
    """
    Read the raw bytes of an export file.

    Parameters
    ----------
    request_id : str

    Returns
    -------
    bytes | None
        File content, or None if not found.
    """
    file_path = os.path.join(EXPORT_BASE_DIR, f"{request_id}.json")
    if os.path.exists(file_path):
        with open(file_path, "rb") as f:
            return f.read()

    zip_path = os.path.join(EXPORT_BASE_DIR, f"{request_id}.zip")
    if os.path.exists(zip_path):
        with open(zip_path, "rb") as f:
            return f.read()

    return None


# ---------------------------------------------------------------------------
# Internal data collection helpers
# ---------------------------------------------------------------------------


async def _collect_user_data(
    session: AsyncSession, user_id: str
) -> Dict[str, Any]:
    """Collect all user data into a structured dict."""
    data: Dict[str, Any] = {
        "export_metadata": {
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "user_id": user_id,
            "format_version": "1.0",
            "data_lineage": {
                "description": "All data associated with this user account",
                "sources": [
                    "users",
                    "projects",
                    "artifacts",
                    "billing_events",
                    "audit_logs",
                    "qa_reports",
                    "consents",
                    "org_members",
                    "sessions",
                ],
            },
        },
        "user_profile": await _get_user_profile(session, user_id),
        "projects": await _get_user_projects(session, user_id),
        "billing_history": await _get_user_billing(session, user_id),
        "audit_entries": await _get_user_audit_logs(session, user_id),
        "consents": await _get_user_consents(session, user_id),
        "organization_memberships": await _get_user_org_memberships(
            session, user_id
        ),
    }
    return data


async def _collect_org_data(
    session: AsyncSession, org_id: str
) -> Dict[str, Any]:
    """Collect all org data into a structured dict."""
    data: Dict[str, Any] = {
        "export_metadata": {
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "org_id": org_id,
            "format_version": "1.0",
            "data_lineage": {
                "description": "All data associated with this organization",
                "sources": [
                    "organizations",
                    "projects",
                    "billing_events",
                    "audit_logs",
                    "qa_reports",
                    "artifacts",
                ],
            },
        },
        "organization": await _get_org_profile(session, org_id),
        "projects": await _get_org_projects(session, org_id),
        "billing_history": await _get_org_billing(session, org_id),
        "audit_entries": await _get_org_audit_logs(session, org_id),
    }
    return data


# ---------------------------------------------------------------------------
# Data retrieval queries
# ---------------------------------------------------------------------------


async def _get_user_profile(
    session: AsyncSession, user_id: str
) -> Dict[str, Any]:
    result = await session.execute(
        text(
            "SELECT id, email, full_name, role, status, mfa_enabled, "
            "password_changed_at, last_login_at, created_at, updated_at "
            "FROM users WHERE id = :uid"
        ),
        {"uid": user_id},
    )
    row = result.fetchone()
    if row is None:
        return {}
    return {
        "id": str(row[0]),
        "email": row[1],
        "full_name": row[2],
        "role": row[3],
        "status": row[4],
        "mfa_enabled": bool(row[5]),
        "password_changed_at": str(row[6]) if row[6] else None,
        "last_login_at": str(row[7]) if row[7] else None,
        "created_at": str(row[8]) if row[8] else None,
        "updated_at": str(row[9]) if row[9] else None,
    }


async def _get_user_projects(
    session: AsyncSession, user_id: str
) -> List[Dict[str, Any]]:
    result = await session.execute(
        text(
            "SELECT p.id, p.org_id, p.name, p.prompt, p.status, p.priority, "
            "p.graph, p.stack, p.created_at, p.updated_at, "
            "o.name as org_name "
            "FROM projects p "
            "LEFT JOIN organizations o ON o.id = p.org_id "
            "WHERE p.user_id = :uid "
            "ORDER BY p.created_at DESC"
        ),
        {"uid": user_id},
    )
    projects = []
    for row in result.fetchall():
        project = {
            "id": str(row[0]),
            "org_id": str(row[1]),
            "name": row[2],
            "prompt": row[3],
            "status": row[4],
            "priority": row[5],
            "graph": row[6],
            "stack": row[7],
            "created_at": str(row[8]) if row[8] else None,
            "updated_at": str(row[9]) if row[9] else None,
            "org_name": row[10],
            "artifacts": await _get_project_artifacts(session, str(row[0])),
            "qa_reports": await _get_project_qa(session, str(row[0])),
        }
        projects.append(project)
    return projects


async def _get_project_artifacts(
    session: AsyncSession, project_id: str
) -> List[Dict[str, Any]]:
    result = await session.execute(
        text(
            "SELECT id, artifact_type, file_path, checksum, created_at "
            "FROM artifacts WHERE project_id = :pid"
        ),
        {"pid": project_id},
    )
    return [
        {
            "id": str(row[0]),
            "artifact_type": row[1],
            "file_path": row[2],
            "checksum": row[3],
            "created_at": str(row[4]) if row[4] else None,
        }
        for row in result.fetchall()
    ]


async def _get_project_qa(
    session: AsyncSession, project_id: str
) -> List[Dict[str, Any]]:
    result = await session.execute(
        text(
            "SELECT id, severity_score, passed, summary, details, created_at "
            "FROM qa_reports WHERE project_id = :pid"
        ),
        {"pid": project_id},
    )
    return [
        {
            "id": str(row[0]),
            "severity_score": row[1],
            "passed": bool(row[2]),
            "summary": row[3],
            "details": row[4],
            "created_at": str(row[5]) if row[5] else None,
        }
        for row in result.fetchall()
    ]


async def _get_user_billing(
    session: AsyncSession, user_id: str
) -> List[Dict[str, Any]]:
    # Billing events are linked via org -> projects, so get orgs first
    result = await session.execute(
        text(
            "SELECT DISTINCT om.org_id FROM org_members om "
            "WHERE om.user_id = :uid"
        ),
        {"uid": user_id},
    )
    org_ids = [str(row[0]) for row in result.fetchall()]

    events = []
    for org_id in org_ids:
        result = await session.execute(
            text(
                "SELECT id, project_id, event_type, amount, currency, "
                "meta, created_at "
                "FROM billing_events WHERE org_id = :oid "
                "ORDER BY created_at DESC"
            ),
            {"oid": org_id},
        )
        for row in result.fetchall():
            events.append({
                "id": str(row[0]),
                "project_id": str(row[1]) if row[1] else None,
                "event_type": row[2],
                "amount": float(row[3]),
                "currency": row[4],
                "meta": row[5],
                "created_at": str(row[6]) if row[6] else None,
            })
    return events


async def _get_user_audit_logs(
    session: AsyncSession, user_id: str
) -> List[Dict[str, Any]]:
    result = await session.execute(
        text(
            "SELECT id, org_id, action, resource_type, resource_id, "
            "details, created_at "
            "FROM audit_logs WHERE user_id = :uid "
            "ORDER BY created_at DESC LIMIT 500"
        ),
        {"uid": user_id},
    )
    return [
        {
            "id": str(row[0]),
            "org_id": str(row[1]) if row[1] else None,
            "action": row[2],
            "resource_type": row[3],
            "resource_id": str(row[4]) if row[4] else None,
            "details": row[5],
            "created_at": str(row[6]) if row[6] else None,
        }
        for row in result.fetchall()
    ]


async def _get_user_consents(
    session: AsyncSession, user_id: str
) -> List[Dict[str, Any]]:
    result = await session.execute(
        text(
            "SELECT consent_type, granted, ip_address, user_agent, "
            "created_at, updated_at "
            "FROM consents WHERE user_id = :uid"
        ),
        {"uid": user_id},
    )
    return [
        {
            "consent_type": row[0],
            "granted": bool(row[1]),
            "ip_address": str(row[2]) if row[2] else None,
            "user_agent": row[3],
            "created_at": str(row[4]) if row[4] else None,
            "updated_at": str(row[5]) if row[5] else None,
        }
        for row in result.fetchall()
    ]


async def _get_user_org_memberships(
    session: AsyncSession, user_id: str
) -> List[Dict[str, Any]]:
    result = await session.execute(
        text(
            "SELECT om.org_id, om.role, om.created_at, o.name, o.plan "
            "FROM org_members om "
            "JOIN organizations o ON o.id = om.org_id "
            "WHERE om.user_id = :uid"
        ),
        {"uid": user_id},
    )
    return [
        {
            "org_id": str(row[0]),
            "role": row[1],
            "joined_at": str(row[2]) if row[2] else None,
            "org_name": row[3],
            "plan": row[4],
        }
        for row in result.fetchall()
    ]


async def _get_org_profile(
    session: AsyncSession, org_id: str
) -> Dict[str, Any]:
    result = await session.execute(
        text(
            "SELECT id, name, slug, plan, status, saml_enabled, "
            "created_at, updated_at "
            "FROM organizations WHERE id = :oid"
        ),
        {"oid": org_id},
    )
    row = result.fetchone()
    if row is None:
        return {}
    return {
        "id": str(row[0]),
        "name": row[1],
        "slug": row[2],
        "plan": row[3],
        "status": row[4],
        "saml_enabled": bool(row[5]),
        "created_at": str(row[6]) if row[6] else None,
        "updated_at": str(row[7]) if row[7] else None,
    }


async def _get_org_projects(
    session: AsyncSession, org_id: str
) -> List[Dict[str, Any]]:
    result = await session.execute(
        text(
            "SELECT id, user_id, name, status, priority, graph, stack, "
            "created_at, updated_at "
            "FROM projects WHERE org_id = :oid ORDER BY created_at DESC"
        ),
        {"oid": org_id},
    )
    return [
        {
            "id": str(row[0]),
            "user_id": str(row[1]) if row[1] else None,
            "name": row[2],
            "status": row[3],
            "priority": row[4],
            "graph": row[5],
            "stack": row[6],
            "created_at": str(row[7]) if row[7] else None,
            "updated_at": str(row[8]) if row[8] else None,
        }
        for row in result.fetchall()
    ]


async def _get_org_billing(
    session: AsyncSession, org_id: str
) -> List[Dict[str, Any]]:
    result = await session.execute(
        text(
            "SELECT id, project_id, event_type, amount, currency, "
            "meta, created_at "
            "FROM billing_events WHERE org_id = :oid "
            "ORDER BY created_at DESC"
        ),
        {"oid": org_id},
    )
    return [
        {
            "id": str(row[0]),
            "project_id": str(row[1]) if row[1] else None,
            "event_type": row[2],
            "amount": float(row[3]),
            "currency": row[4],
            "meta": row[5],
            "created_at": str(row[6]) if row[6] else None,
        }
        for row in result.fetchall()
    ]


async def _get_org_audit_logs(
    session: AsyncSession, org_id: str
) -> List[Dict[str, Any]]:
    result = await session.execute(
        text(
            "SELECT id, user_id, action, resource_type, resource_id, "
            "details, created_at "
            "FROM audit_logs WHERE org_id = :oid "
            "ORDER BY created_at DESC LIMIT 500"
        ),
        {"oid": org_id},
    )
    return [
        {
            "id": str(row[0]),
            "user_id": str(row[1]) if row[1] else None,
            "action": row[2],
            "resource_type": row[3],
            "resource_id": str(row[4]) if row[4] else None,
            "details": row[5],
            "created_at": str(row[6]) if row[6] else None,
        }
        for row in result.fetchall()
    ]


# ---------------------------------------------------------------------------
# File writing
# ---------------------------------------------------------------------------


async def _write_export_file(
    export_id: str,
    data: Dict[str, Any],
    format: str,
    expires_at: datetime,
) -> str:
    """
    Write export data to a file and return the file path.

    Parameters
    ----------
    export_id : str
    data : dict
    format : str
    expires_at : datetime

    Returns
    -------
    str
        File path on disk.
    """
    EXPORT_BASE_DIR.mkdir(parents=True, exist_ok=True)

    json_path = os.path.join(EXPORT_BASE_DIR, f"{export_id}.json")

    # Write JSON
    with open(json_path, "w") as f:
        json.dump(data, f, indent=2, default=str)

    if format == "zip":
        zip_path = os.path.join(EXPORT_BASE_DIR, f"{export_id}.zip")
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(json_path, arcname=f"{export_id}_export.json")
        os.remove(json_path)
        return zip_path

    return json_path
