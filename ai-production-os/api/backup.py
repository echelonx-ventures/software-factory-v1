"""
Backup Management API for AI Production OS.

Provides REST endpoints for listing, triggering, monitoring, restoring,
and deleting backups.  All endpoints require admin authentication.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_db_session
from core.logging_config import get_logger
from scripts.backup_db import (
    BackupType,
    perform_backup,
    rotate_backups,
    get_backup_config,
)

logger = get_logger("backup_api")

router = APIRouter(prefix="/admin/backups", tags=["backups"])


# ---------------------------------------------------------------------------
# Request/Response models
# ---------------------------------------------------------------------------


class ManualBackupRequest(BaseModel):
    """Request to trigger a manual backup."""
    type: str = Field(default="full", description="Backup type: full, incremental, schema")
    org_id: str = Field(default="default", max_length=256)
    verify: bool = Field(default=False, description="Verify backup after creation")


class RestoreRequest(BaseModel):
    """Request to restore from a backup."""
    backup_id: str = Field(..., description="Backup identifier")
    source: str = Field(..., description="S3 URI or local path")
    force: bool = Field(default=False, description="Force restore (drop existing)")
    confirm: bool = Field(
        False,
        description="Confirmation flag -- must be True to proceed",
    )
    target_time: Optional[str] = Field(
        None, description="ISO-8601 timestamp for PITR"
    )


class BackupInfo(BaseModel):
    """Information about a stored backup."""
    id: str
    type: str
    org_id: str
    timestamp: str
    size_bytes: int
    compressed_size_bytes: int
    storage_uri: str
    status: str
    verified: bool = False
    rotation_eligible: bool = False


class BackupMetrics(BaseModel):
    """Aggregate backup metrics."""
    total_backups: int
    total_size_bytes: int
    average_duration_sec: float
    success_rate: float
    oldest_backup_age_hours: float
    newest_backup_age_hours: float
    by_type: dict[str, int]


class BackupStatusResponse(BaseModel):
    """Status of a backup operation."""
    backup_id: str
    status: str  # pending, in_progress, completed, failed
    progress_percent: float
    started_at: str
    completed_at: Optional[str] = None
    error: Optional[str] = None
    details: Optional[dict] = None


# ---------------------------------------------------------------------------
# In-memory state (replace with DB-backed storage in production)
# ---------------------------------------------------------------------------

# Active backup operations keyed by backup_id
_active_backups: dict[str, dict] = {}


def _generate_backup_id() -> str:
    """Generate a unique backup identifier."""
    import uuid
    return f"bk-{uuid.uuid4().hex[:12]}"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# GET /admin/backups - List backups
# ---------------------------------------------------------------------------


@router.get("", response_model=list[BackupInfo])
async def list_backups(
    backup_type: Optional[str] = Query(None, description="Filter by type"),
    org_id: Optional[str] = Query(None, description="Filter by org"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_db_session),
):
    """
    List all backups with optional filtering.

    In production this would query a backups table. For now it returns
    the list of known active operations.
    """
    config = get_backup_config()
    storage = config.storage

    backups: list[BackupInfo] = []

    # Gather from active backups
    for bid, bdata in _active_backups.items():
        btype = bdata.get("type", "full")
        if backup_type and btype != backup_type:
            continue
        if org_id and bdata.get("org_id") != org_id:
            continue

        backups.append(
            BackupInfo(
                id=bid,
                type=btype,
                org_id=bdata.get("org_id", "default"),
                timestamp=bdata.get("started_at", _now_iso()),
                size_bytes=bdata.get("raw_size_bytes", 0),
                compressed_size_bytes=bdata.get("compressed_size_bytes", 0),
                storage_uri=bdata.get("storage_uri", ""),
                status=bdata.get("status", "pending"),
                verified=bdata.get("verified", False),
            )
        )

    # Sort by timestamp descending
    backups.sort(key=lambda b: b.timestamp, reverse=True)

    return backups[offset : offset + limit]


# ---------------------------------------------------------------------------
# POST /admin/backups - Trigger manual backup
# ---------------------------------------------------------------------------


@router.post("", response_model=BackupStatusResponse)
async def trigger_backup(
    req: ManualBackupRequest,
    session: AsyncSession = Depends(get_db_session),
):
    """
    Trigger a manual backup.

    The backup runs synchronously in this endpoint. For large databases,
    consider an async worker approach.
    """
    backup_type_str = req.type.lower()
    if backup_type_str not in ("full", "incremental", "schema"):
        raise HTTPException(status_code=400, detail=f"Invalid backup type: {req.type}")

    backup_type = BackupType(backup_type_str)
    backup_id = _generate_backup_id()

    # Track in active backups
    _active_backups[backup_id] = {
        "id": backup_id,
        "type": backup_type_str,
        "org_id": req.org_id,
        "status": "in_progress",
        "started_at": _now_iso(),
        "progress_percent": 0,
    }

    logger.info(
        "Manual backup triggered",
        backup_id=backup_id,
        type=backup_type_str,
        org_id=req.org_id,
    )

    try:
        result = perform_backup(
            backup_type=backup_type,
            org_id=req.org_id,
            verify=req.verify,
        )

        _active_backups[backup_id].update(
            {
                "status": result.get("status", "completed"),
                "completed_at": _now_iso(),
                "progress_percent": 100.0,
                "raw_size_bytes": result.get("raw_size_bytes", 0),
                "compressed_size_bytes": result.get("compressed_size_bytes", 0),
                "storage_uri": result.get("storage_uri", ""),
                "verified": req.verify,
            }
        )

        return BackupStatusResponse(
            backup_id=backup_id,
            status=result.get("status", "completed"),
            progress_percent=100.0,
            started_at=_active_backups[backup_id]["started_at"],
            completed_at=_now_iso(),
            details=result,
        )

    except Exception as exc:
        _active_backups[backup_id].update(
            {
                "status": "failed",
                "completed_at": _now_iso(),
                "error": str(exc),
            }
        )
        logger.error("Backup failed", backup_id=backup_id, error=str(exc))
        raise HTTPException(status_code=500, detail=str(exc))


# ---------------------------------------------------------------------------
# GET /admin/backups/{backup_id}/status - Backup status
# ---------------------------------------------------------------------------


@router.get("/{backup_id}/status", response_model=BackupStatusResponse)
async def get_backup_status(
    backup_id: str,
    session: AsyncSession = Depends(get_db_session),
):
    """Get the status of a specific backup operation."""
    if backup_id not in _active_backups:
        raise HTTPException(status_code=404, detail=f"Backup {backup_id} not found")

    bdata = _active_backups[backup_id]
    return BackupStatusResponse(
        backup_id=backup_id,
        status=bdata.get("status", "pending"),
        progress_percent=bdata.get("progress_percent", 0.0),
        started_at=bdata.get("started_at", _now_iso()),
        completed_at=bdata.get("completed_at"),
        error=bdata.get("error"),
        details=bdata,
    )


# ---------------------------------------------------------------------------
# POST /admin/backups/{backup_id}/restore - Restore from backup
# ---------------------------------------------------------------------------


@router.post("/{backup_id}/restore")
async def restore_backup(
    backup_id: str,
    req: RestoreRequest,
    session: AsyncSession = Depends(get_db_session),
):
    """
    Restore from a backup.

    Requires ``confirm=True`` to prevent accidental restores.
    A safety-net backup is created automatically before the restore.
    """
    if not req.confirm:
        raise HTTPException(
            status_code=400,
            detail="Restore requires confirm=True. "
            "Set this flag to acknowledge the operation will overwrite data.",
        )

    if backup_id not in _active_backups:
        raise HTTPException(status_code=404, detail=f"Backup {backup_id} not found")

    source = req.source or _active_backups[backup_id].get("storage_uri")
    if not source:
        raise HTTPException(
            status_code=400,
            detail="No backup source available. Provide 'source' in the request.",
        )

    logger.info(
        "Restore initiated",
        backup_id=backup_id,
        source=source,
        target_time=req.target_time,
    )

    try:
        from scripts.restore_db import restore_backup as restore_db

        result = restore_db(
            source=source,
            target_time=req.target_time,
            force=req.force,
            verify_after=True,
            safety_net=True,
        )

        _active_backups[backup_id]["status"] = result.get("status", "completed")

        return {
            "backup_id": backup_id,
            "status": result.get("status"),
            "message": "Restore completed" if result["status"] == "completed" else "Restore failed",
            "details": result,
        }

    except Exception as exc:
        logger.error("Restore failed", backup_id=backup_id, error=str(exc))
        raise HTTPException(status_code=500, detail=str(exc))


# ---------------------------------------------------------------------------
# DELETE /admin/backups/{backup_id} - Delete backup
# ---------------------------------------------------------------------------


@router.delete("/{backup_id}")
async def delete_backup(
    backup_id: str,
    session: AsyncSession = Depends(get_db_session),
):
    """
    Delete a backup.

    This removes the backup from storage (S3 or local).
    The backup record is retained for audit purposes.
    """
    if backup_id not in _active_backups:
        raise HTTPException(status_code=404, detail=f"Backup {backup_id} not found")

    bdata = _active_backups[backup_id]
    storage_uri = bdata.get("storage_uri", "")

    if not storage_uri:
        # Just remove from active backups
        del _active_backups[backup_id]
        return {"deleted": True, "backup_id": backup_id}

    try:
        if storage_uri.startswith("s3://"):
            import boto3
            config = get_backup_config()
            s3 = boto3.client("s3", region_name=config.storage.region)
            parts = storage_uri.replace("s3://", "").split("/", 1)
            bucket = parts[0]
            key = parts[1]
            s3.delete_object(Bucket=bucket, Key=key)
        else:
            from pathlib import Path
            Path(storage_uri).unlink(missing_ok=True)

        # Mark as deleted but keep record
        bdata["status"] = "deleted"

        return {
            "deleted": True,
            "backup_id": backup_id,
            "storage_uri": storage_uri,
        }

    except Exception as exc:
        logger.error("Delete failed", backup_id=backup_id, error=str(exc))
        raise HTTPException(status_code=500, detail=str(exc))


# ---------------------------------------------------------------------------
# GET /admin/backups/metrics - Backup metrics
# ---------------------------------------------------------------------------


@router.get("/metrics", response_model=BackupMetrics)
async def get_backup_metrics(
    session: AsyncSession = Depends(get_db_session),
):
    """
    Return aggregate backup metrics:
    - Total count and size
    - Average duration
    - Success rate
    - Age of oldest/newest backup
    - Counts by type
    """
    backups = list(_active_backups.values())

    if not backups:
        return BackupMetrics(
            total_backups=0,
            total_size_bytes=0,
            average_duration_sec=0,
            success_rate=0.0,
            oldest_backup_age_hours=0,
            newest_backup_age_hours=0,
            by_type={},
        )

    total_size = sum(b.get("compressed_size_bytes", 0) for b in backups)
    completed = [b for b in backups if b.get("status") == "completed"]
    failed = [b for b in backups if b.get("status") == "failed"]

    # Duration calculation
    durations = []
    for b in backups:
        started = b.get("started_at")
        finished = b.get("completed_at")
        if started and finished:
            try:
                t_start = datetime.fromisoformat(started)
                t_end = datetime.fromisoformat(finished)
                durations.append((t_end - t_start).total_seconds())
            except ValueError:
                pass

    avg_duration = sum(durations) / len(durations) if durations else 0

    # Age calculation
    now = datetime.now(timezone.utc)
    ages = []
    for b in backups:
        started = b.get("started_at")
        if started:
            try:
                t_start = datetime.fromisoformat(started)
                ages.append((now - t_start).total_seconds() / 3600)
            except ValueError:
                pass

    oldest_age = max(ages) if ages else 0
    newest_age = min(ages) if ages else 0

    # Counts by type
    by_type: dict[str, int] = {}
    for b in backups:
        t = b.get("type", "unknown")
        by_type[t] = by_type.get(t, 0) + 1

    success_rate = (len(completed) / len(backups) * 100) if backups else 0

    return BackupMetrics(
        total_backups=len(backups),
        total_size_bytes=total_size,
        average_duration_sec=round(avg_duration, 2),
        success_rate=round(success_rate, 2),
        oldest_backup_age_hours=round(oldest_age, 2),
        newest_backup_age_hours=round(newest_age, 2),
        by_type=by_type,
    )
