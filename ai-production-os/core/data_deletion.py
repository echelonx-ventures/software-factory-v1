"""
Right to Be Forgotten (GDPR Article 17) for AI Production OS.

Full data deletion workflow:
- Delete user account and all sessions
- Anonymize user's audit logs
- Delete all personal data (name, email) from user records
- Soft-delete user's projects (anonymize, preserve billing)
- Anonymize billing records
- Delete all artifacts associated with user's projects
- Remove from all orgs (transfer ownership first if last owner)

All deletion requests are tracked with status in deletion_requests table.
A 30-day grace period is enforced before actual deletion.

Usage:
    from core.data_deletion import (
        execute_right_to_be_forgotten,
        get_deletion_status,
        schedule_deletion,
    )
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger("data_deletion")

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

DEFAULT_GRACE_PERIOD_DAYS: int = 30

# ---------------------------------------------------------------------------
# Deletion scheduling
# ---------------------------------------------------------------------------


async def schedule_deletion(
    session: AsyncSession,
    user_id: str,
    delay_days: int = DEFAULT_GRACE_PERIOD_DAYS,
    requested_by: Optional[str] = None,
    reason: Optional[str] = None,
) -> str:
    """
    Schedule a deletion request with a grace period.

    The actual deletion will occur after the grace period (default 30 days).
    During the grace period, the deletion can be cancelled.

    Parameters
    ----------
    session : AsyncSession
    user_id : str
        The user whose data should be deleted.
    delay_days : int
        Days to wait before executing deletion (grace period).
    requested_by : str | None
        UUID of the requesting user/admin.
    reason : str | None
        Reason for deletion request.

    Returns
    -------
    str
        The deletion request UUID.
    """
    request_id = str(uuid.uuid4())
    scheduled_at = datetime.now(timezone.utc) + timedelta(days=delay_days)

    await session.execute(
        text(
            "INSERT INTO deletion_requests (id, user_id, status, scheduled_at, requested_by, reason) "
            "VALUES (:id, :user_id, 'scheduled', :scheduled_at, :requested_by, :reason)"
        ),
        {
            "id": request_id,
            "user_id": user_id,
            "scheduled_at": scheduled_at,
            "requested_by": requested_by,
            "reason": reason,
        },
    )

    # Log privacy audit
    await session.execute(
        text(
            "INSERT INTO privacy_audit (action, user_id, performed_by, details) "
            "VALUES (:action, :user_id, :performed_by, :details)"
        ),
        {
            "action": "deletion",
            "user_id": user_id,
            "performed_by": requested_by,
            "details": json.dumps({
                "request_id": request_id,
                "scheduled_at": scheduled_at.isoformat(),
                "grace_period_days": delay_days,
                "reason": reason,
            }),
        },
    )

    await session.commit()

    logger.info(
        "deletion_scheduled",
        request_id=request_id,
        user_id=user_id,
        scheduled_at=scheduled_at.isoformat(),
    )
    return request_id


# ---------------------------------------------------------------------------
# Deletion execution
# ---------------------------------------------------------------------------


async def execute_right_to_be_forgotten(
    session: AsyncSession,
    user_id: str,
    org_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Execute full data deletion for a user (GDPR Article 17).

    This performs the actual deletion:
    1. Delete user sessions
    2. Anonymize audit logs
    3. Soft-delete and anonymize user's projects
    4. Anonymize billing records
    5. Delete artifacts
    6. Remove from orgs (transfer ownership if needed)
    7. Delete user account

    Parameters
    ----------
    session : AsyncSession
    user_id : str
        The user to delete.
    org_id : str | None
        If provided, only delete data within this org scope.

    Returns
    -------
    dict
        Summary of deleted resources.
    """
    summary: Dict[str, Any] = {
        "sessions_deleted": 0,
        "audit_logs_anonymized": 0,
        "projects_soft_deleted": 0,
        "billing_records_anonymized": 0,
        "artifacts_deleted": 0,
        "org_memberships_removed": 0,
        "refresh_tokens_deleted": 0,
        "oauth_accounts_deleted": 0,
        "consents_revoked": 0,
        "cookie_preferences_deleted": 0,
        "user_deleted": False,
    }

    # Verify user exists
    result = await session.execute(
        text("SELECT id, email, full_name FROM users WHERE id = :uid"),
        {"uid": user_id},
    )
    user_row = result.fetchone()
    if user_row is None:
        raise ValueError(f"User {user_id} not found")

    # -----------------------------------------------------------------------
    # 1. Delete all user sessions
    # -----------------------------------------------------------------------
    result = await session.execute(
        text("DELETE FROM sessions WHERE user_id = :uid"),
        {"uid": user_id},
    )
    summary["sessions_deleted"] = result.rowcount or 0

    # -----------------------------------------------------------------------
    # 2. Delete refresh tokens
    # -----------------------------------------------------------------------
    result = await session.execute(
        text("DELETE FROM refresh_tokens WHERE user_id = :uid"),
        {"uid": user_id},
    )
    summary["refresh_tokens_deleted"] = result.rowcount or 0

    # -----------------------------------------------------------------------
    # 3. Delete OAuth accounts
    # -----------------------------------------------------------------------
    result = await session.execute(
        text("DELETE FROM oauth_accounts WHERE user_id = :uid"),
        {"uid": user_id},
    )
    summary["oauth_accounts_deleted"] = result.rowcount or 0

    # -----------------------------------------------------------------------
    # 4. Anonymize audit logs (replace user_id with "deleted_user_{id}")
    #    We set user_id to NULL since it's a UUID FK, but record the
    #    anonymization in details
    # -----------------------------------------------------------------------
    result = await session.execute(
        text(
            "UPDATE audit_logs SET user_id = NULL, "
            "details = jsonb_set(details, '{anonymized}', 'true') "
            "WHERE user_id = :uid"
        ),
        {"uid": user_id},
    )
    summary["audit_logs_anonymized"] = result.rowcount or 0

    # -----------------------------------------------------------------------
    # 5. Get user's projects for artifact deletion and soft-delete
    # -----------------------------------------------------------------------
    projects_result = await session.execute(
        text("SELECT id, org_id FROM projects WHERE user_id = :uid"),
        {"uid": user_id},
    )
    user_projects = projects_result.fetchall()

    for proj_id, proj_org_id in user_projects:
        if org_id and proj_org_id != org_id:
            continue

        # Delete artifacts for this project
        artifacts_result = await session.execute(
            text(
                "DELETE FROM artifacts WHERE project_id = :pid RETURNING file_path"
            ),
            {"pid": proj_id},
        )
        artifact_files = [row[0] for row in artifacts_result.fetchall()]
        summary["artifacts_deleted"] += len(artifact_files)

        # Soft-delete project and anonymize
        await session.execute(
            text(
                "UPDATE projects SET "
                "status = 'deleted', "
                "name = '[Deleted]', "
                "prompt = '[Deleted]', "
                "user_id = NULL, "
                "updated_at = :now "
                "WHERE id = :pid"
            ),
            {"pid": proj_id, "now": datetime.now(timezone.utc)},
        )
        summary["projects_soft_deleted"] += 1

    # -----------------------------------------------------------------------
    # 6. Anonymize billing records (keep amounts, remove PII from meta)
    # -----------------------------------------------------------------------
    result = await session.execute(
        text(
            "UPDATE billing_events SET "
            "meta = meta - 'user_email' - 'user_name' - 'user_id' "
            "WHERE meta->>'user_id' = :uid"
        ),
        {"uid": user_id},
    )
    summary["billing_records_anonymized"] = result.rowcount or 0

    # -----------------------------------------------------------------------
    # 7. Remove user from org memberships, handle ownership transfer
    # -----------------------------------------------------------------------
    memberships_result = await session.execute(
        text(
            "SELECT om.org_id, om.role, o.owner_id "
            "FROM org_members om "
            "JOIN organizations o ON o.id = om.org_id "
            "WHERE om.user_id = :uid"
        ),
        {"uid": user_id},
    )
    memberships = memberships_result.fetchall()

    for mem_org_id, mem_role, current_owner_id in memberships:
        if org_id and mem_org_id != org_id:
            continue

        # If user is the owner, transfer to next admin or leave NULL
        if mem_role == "owner" or str(current_owner_id) == user_id:
            next_owner_result = await session.execute(
                text(
                    "SELECT user_id FROM org_members "
                    "WHERE org_id = :oid AND role IN ('owner', 'admin') "
                    "AND user_id != :uid "
                    "ORDER BY created_at LIMIT 1"
                ),
                {"oid": mem_org_id, "uid": user_id},
            )
            next_owner = next_owner_result.fetchone()
            if next_owner:
                await session.execute(
                    text(
                        "UPDATE organizations SET owner_id = :new_owner "
                        "WHERE id = :oid AND owner_id = :old_owner"
                    ),
                    {
                        "new_owner": next_owner[0],
                        "oid": mem_org_id,
                        "old_owner": user_id,
                    },
                )
            else:
                # No replacement found - keep org but clear owner
                await session.execute(
                    text(
                        "UPDATE organizations SET owner_id = NULL "
                        "WHERE id = :oid AND owner_id = :old_owner"
                    ),
                    {"oid": mem_org_id, "old_owner": user_id},
                )
                # Issued invoices stay: they are accounting records
                await session.execute(
                    text("DELETE FROM billing_details WHERE org_id = :oid"), {"oid": mem_org_id}
                )

        # Remove membership
        await session.execute(
            text(
                "DELETE FROM org_members WHERE org_id = :oid AND user_id = :uid"
            ),
            {"oid": mem_org_id, "uid": user_id},
        )
        summary["org_memberships_removed"] += 1

    # -----------------------------------------------------------------------
    # 8. Revoke all consents
    # -----------------------------------------------------------------------
    result = await session.execute(
        text(
            "UPDATE consents SET granted = FALSE, updated_at = :now "
            "WHERE user_id = :uid"
        ),
        {"now": datetime.now(timezone.utc), "uid": user_id},
    )
    summary["consents_revoked"] = result.rowcount or 0

    # -----------------------------------------------------------------------
    # 9. Delete cookie preferences
    # -----------------------------------------------------------------------
    result = await session.execute(
        text("DELETE FROM cookie_preferences WHERE user_id = :uid"),
        {"uid": user_id},
    )
    summary["cookie_preferences_deleted"] = result.rowcount or 0

    # -----------------------------------------------------------------------
    # 10. Delete the user account (CASCADE handles password_history, etc.)
    # -----------------------------------------------------------------------
    await session.execute(
        text("DELETE FROM users WHERE id = :uid"),
        {"uid": user_id},
    )
    summary["user_deleted"] = True

    # -----------------------------------------------------------------------
    # 11. Update deletion request status
    # -----------------------------------------------------------------------
    await session.execute(
        text(
            "UPDATE deletion_requests SET status = 'completed', "
            "completed_at = :now WHERE user_id = :uid AND status != 'completed'"
        ),
        {"now": datetime.now(timezone.utc), "uid": user_id},
    )

    # Log privacy audit
    await session.execute(
        text(
            "INSERT INTO privacy_audit (action, user_id, details) "
            "VALUES (:action, :user_id, :details)"
        ),
        {
            "action": "deletion",
            "user_id": user_id,
            "details": json.dumps({
                "action": "account_deleted",
                "summary": summary,
            }),
        },
    )

    await session.commit()

    logger.info(
        "right_to_be_forgotten_executed",
        user_id=user_id,
        summary=summary,
    )
    return summary


# ---------------------------------------------------------------------------
# Deletion status tracking
# ---------------------------------------------------------------------------


async def get_deletion_status(
    session: AsyncSession,
    request_id: str,
) -> Optional[Dict[str, Any]]:
    """
    Get the status of a deletion request.

    Parameters
    ----------
    session : AsyncSession
    request_id : str

    Returns
    -------
    dict | None
        Deletion request details, or None if not found.
    """
    result = await session.execute(
        text(
            "SELECT id, user_id, status, scheduled_at, completed_at, "
            "requested_by, reason, created_at "
            "FROM deletion_requests WHERE id = :rid"
        ),
        {"rid": request_id},
    )
    row = result.fetchone()
    if row is None:
        return None

    return {
        "id": str(row[0]),
        "user_id": str(row[1]),
        "status": row[2],
        "scheduled_at": str(row[3]) if row[3] else None,
        "completed_at": str(row[4]) if row[4] else None,
        "requested_by": str(row[5]) if row[5] else None,
        "reason": row[6],
        "created_at": str(row[7]),
    }


async def cancel_deletion(
    session: AsyncSession,
    request_id: str,
) -> bool:
    """
    Cancel a pending/scheduled deletion request.

    Parameters
    ----------
    session : AsyncSession
    request_id : str

    Returns
    -------
    bool
        True if the deletion was cancelled, False if not found or already completed.
    """
    result = await session.execute(
        text(
            "UPDATE deletion_requests SET status = 'cancelled' "
            "WHERE id = :rid AND status IN ('pending', 'scheduled')"
        ),
        {"rid": request_id},
    )

    cancelled = (result.rowcount or 0) > 0

    if cancelled:
        await session.execute(
            text(
                "INSERT INTO privacy_audit (action, user_id, details) "
                "SELECT 'deletion', user_id, :details "
                "FROM deletion_requests WHERE id = :rid"
            ),
            {
                "rid": request_id,
                "details": json.dumps({
                    "action": "deletion_cancelled",
                    "request_id": request_id,
                }),
            },
        )
        await session.commit()

    return cancelled


# ---------------------------------------------------------------------------
# Scheduled deletion processor
# ---------------------------------------------------------------------------


async def process_scheduled_deletions(session: AsyncSession) -> int:
    """
    Process all scheduled deletions that have passed their scheduled_at time.

    This should be called by a daily cron job. It picks up all scheduled
    deletions where scheduled_at <= now and executes them.

    Returns
    -------
    int
        Number of deletions processed.
    """
    now = datetime.now(timezone.utc)

    # Find due deletion requests
    result = await session.execute(
        text(
            "SELECT id, user_id FROM deletion_requests "
            "WHERE status = 'scheduled' AND scheduled_at <= :now "
            "FOR UPDATE SKIP LOCKED"
        ),
        {"now": now},
    )
    due_deletions = result.fetchall()

    processed = 0
    for req_id, uid in due_deletions:
        try:
            # Mark as processing
            await session.execute(
                text(
                    "UPDATE deletion_requests SET status = 'processing' "
                    "WHERE id = :rid"
                ),
                {"rid": req_id},
            )
            await session.commit()

            # Execute the deletion
            summary = await execute_right_to_be_forgotten(
                session, str(uid)
            )

            # Update with completion details
            await session.execute(
                text(
                    "UPDATE deletion_requests SET status = 'completed', "
                    "completed_at = :now WHERE id = :rid"
                ),
                {"now": now, "rid": req_id},
            )

            processed += 1
            logger.info(
                "scheduled_deletion_processed",
                request_id=req_id,
                user_id=str(uid),
                summary=summary,
            )
        except Exception as exc:
            logger.error(
                "scheduled_deletion_failed",
                request_id=req_id,
                user_id=str(uid),
                error=str(exc),
            )
            await session.execute(
                text(
                    "UPDATE deletion_requests SET status = 'failed' "
                    "WHERE id = :rid"
                ),
                {"rid": req_id},
            )
            try:
                await session.commit()
            except Exception:
                await session.rollback()

    return processed
