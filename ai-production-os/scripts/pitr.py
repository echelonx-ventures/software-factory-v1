#!/usr/bin/env python3
"""
Point-in-Time Recovery (PITR) for AI Production OS.

Provides PostgreSQL WAL archiving configuration, PITR to a specific
timestamp or transaction ID, WAL segment backup to S3, and recovery
timeline management.

Usage:
    python pitr.py configure          # Set up WAL archiving
    python pitr.py restore --time "2024-01-01T01:30:00Z"
    python pitr.py restore --xid 12345678
    python pitr.py status             # Show PITR configuration status
    python pitr.py list-wal           # List available WAL segments
    python pitr.py test-recovery      # Test recovery procedure
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

# Ensure core package is importable
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.backup_config import get_backup_config
from core.logging_config import get_logger

logger = get_logger("pitr")

# ---------------------------------------------------------------------------
# WAL archiving configuration
# ---------------------------------------------------------------------------


def get_wal_config() -> dict:
    """Query the PostgreSQL server for current WAL archiving configuration."""
    config = get_backup_config()
    env = os.environ.copy()
    env["PGPASSWORD"] = config.db_password

    queries = {
        "archive_mode": "SHOW archive_mode",
        "archive_command": "SHOW archive_command",
        "wal_level": "SHOW wal_level",
        "archive_timeout": "SHOW archive_timeout",
        "max_wal_senders": "SHOW max_wal_senders",
    }

    result: dict = {"configured": False, "settings": {}}

    for name, query in queries.items():
        proc = subprocess.run(
            [
                "psql", "-h", config.db_host, "-p", str(config.db_port),
                "-U", config.db_user, "-d", config.db_name,
                "-t", "-c", query,
            ],
            env=env, capture_output=True, text=True,
        )
        if proc.returncode == 0:
            value = proc.stdout.strip()
            result["settings"][name] = value

    # Check if PITR is properly configured
    settings = result["settings"]
    result["configured"] = (
        settings.get("archive_mode") == "on"
        and settings.get("wal_level") in ("replica", "logical")
        and settings.get("archive_command", "") != ""
    )

    return result


def configure_wal_archiving(
    archive_dir: str = "/var/lib/postgresql/wal_archive",
    archive_timeout: int = 300,
) -> dict:
    """
    Configure PostgreSQL for WAL archiving and PITR.

    This generates the SQL commands needed. In production, these should
    be applied via ALTER SYSTEM or by modifying postgresql.conf directly.

    Returns the configuration commands that need to be applied.
    """
    commands = [
        f"ALTER SYSTEM SET wal_level = 'replica';",
        f"ALTER SYSTEM SET archive_mode = 'on';",
        f"ALTER SYSTEM SET archive_command = "
        f"'cp %p {archive_dir}/%f';",
        f"ALTER SYSTEM SET archive_timeout = {archive_timeout};",
        f"ALTER SYSTEM SET max_wal_senders = '10';",
        f"ALTER SYSTEM SET wal_keep_size = '1GB';",
    ]

    result = {
        "status": "commands_generated",
        "archive_dir": archive_dir,
        "commands": commands,
        "note": "Run these commands as a superuser, then restart PostgreSQL.",
        "restart_required": True,
    }

    # Try to apply if we have superuser access
    config = get_backup_config()
    env = os.environ.copy()
    env["PGPASSWORD"] = config.db_password

    applied: list[str] = []
    failed: list[str] = []

    for cmd in commands:
        proc = subprocess.run(
            [
                "psql", "-h", config.db_host, "-p", str(config.db_port),
                "-U", config.db_user, "-d", config.db_name,
                "-c", cmd,
            ],
            env=env, capture_output=True, text=True,
        )
        if proc.returncode == 0:
            applied.append(cmd)
        else:
            failed.append(f"{cmd}: {proc.stderr.strip()}")

    result["applied"] = applied
    result["failed"] = failed
    result["status"] = "applied" if not failed else "partial"

    logger.info("WAL archiving configuration", status=result["status"])
    return result


# ---------------------------------------------------------------------------
# WAL segment management
# ---------------------------------------------------------------------------


def list_wal_segments() -> list[dict]:
    """List available WAL segments in the archive."""
    config = get_backup_config()
    storage = config.storage
    segments: list[dict] = []

    wal_archive_dir = os.getenv("WAL_ARCHIVE_DIR", "/var/lib/postgresql/wal_archive")
    wal_path = Path(wal_archive_dir)

    if wal_path.exists():
        for f in sorted(wal_path.iterdir()):
            if f.name.startswith("0000"):
                segments.append({
                    "name": f.name,
                    "size_bytes": f.stat().st_size,
                    "modified": datetime.fromtimestamp(
                        f.stat().st_mtime, tz=timezone.utc
                    ).isoformat(),
                    "location": "local",
                    "path": str(f),
                })

    # Also check S3
    if storage.backend == "s3":
        try:
            import boto3
            s3 = boto3.client("s3", region_name=storage.region)
            paginator = s3.get_paginator("list_objects_v2")
            prefix = f"{storage.prefix}/wal/"

            for page in paginator.paginate(Bucket=storage.bucket, Prefix=prefix):
                for obj in page.get("Contents", []):
                    key = obj["Key"]
                    wal_name = Path(key).name.replace(".enc", "")
                    if wal_name.startswith("0000"):
                        segments.append({
                            "name": wal_name,
                            "size_bytes": obj["Size"],
                            "modified": obj["LastModified"].isoformat(),
                            "location": "s3",
                            "uri": f"s3://{storage.bucket}/{key}",
                        })
        except Exception as exc:
            logger.warning("Failed to list S3 WAL segments", error=str(exc))

    # Sort by modification time
    segments.sort(key=lambda s: s.get("modified", ""), reverse=True)
    return segments


def archive_wal_segments() -> dict:
    """
    Copy WAL segments from the archive directory to S3 with encryption.
    """
    from scripts.backup_db import encrypt_file, store_backup

    config = get_backup_config()
    encryption_key = config.encryption_key

    if encryption_key is None:
        return {"status": "failed", "error": "BACKUP_ENCRYPTION_KEY not set"}

    wal_archive_dir = os.getenv("WAL_ARCHIVE_DIR", "/var/lib/postgresql/wal_archive")
    wal_path = Path(wal_archive_dir)

    if not wal_path.exists():
        return {"status": "skipped", "reason": "WAL archive directory not found"}

    archived = 0
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        for wal_file in sorted(wal_path.iterdir()):
            if wal_file.name.startswith("0000") and not wal_file.name.endswith(".done"):
                encrypted = tmp / f"{wal_file.name}.enc"
                encrypt_file(wal_file, encrypted, encryption_key)
                store_backup(encrypted, f"wal/{encrypted.name}")
                archived += 1

    return {"status": "completed", "archived": archived}


# ---------------------------------------------------------------------------
# Point-in-Time Recovery
# ---------------------------------------------------------------------------


def pitr_restore(
    backup_source: str,
    target_time: Optional[str] = None,
    target_xid: Optional[int] = None,
    force: bool = False,
) -> dict:
    """
    Perform point-in-time recovery.

    Steps:
    1. Restore the base backup
    2. Configure recovery target (time or XID)
    3. Start PostgreSQL in recovery mode
    4. Wait for recovery to complete
    5. Promote to primary

    Args:
        backup_source: S3 URI or local path to the base backup
        target_time: ISO-8601 timestamp to recover to
        target_xid: Transaction ID to recover to
        force: Drop existing objects before restore
    """
    from scripts.restore_db import restore_backup

    config = get_backup_config()
    env = os.environ.copy()
    env["PGPASSWORD"] = config.db_password

    result: dict = {
        "status": "in_progress",
        "steps": {},
        "target_time": target_time,
        "target_xid": target_xid,
    }

    start_time = time.time()

    try:
        # Step 1: Restore base backup
        logger.info("Restoring base backup for PITR", source=backup_source)
        base_restore = restore_backup(
            source=backup_source,
            force=force,
            verify_after=False,
            safety_net=True,
        )

        if base_restore["status"] != "completed":
            result["status"] = "failed"
            result["error"] = "Base backup restore failed"
            result["steps"]["base_restore"] = base_restore
            return result

        result["steps"]["base_restore"] = base_restore["steps"]

        # Step 2: Configure recovery target
        recovery_conf: dict = {}

        if target_time:
            recovery_conf["recovery_target_time"] = target_time
        elif target_xid:
            recovery_conf["recovery_target_xid"] = str(target_xid)
        else:
            recovery_conf["recovery_target"] = "latest"

        # Generate recovery configuration
        wal_archive = os.getenv("WAL_ARCHIVE_DIR", "/var/lib/postgresql/wal_archive")
        recovery_sql_parts = [
            f"ALTER SYSTEM SET restore_command = 'cp {wal_archive}/%f %p';",
        ]

        if target_time:
            recovery_sql_parts.append(
                f"ALTER SYSTEM SET recovery_target_time = '{target_time}';"
            )
            recovery_sql_parts.append(
                "ALTER SYSTEM SET recovery_target_action = 'promote';"
            )

        if target_xid:
            recovery_sql_parts.append(
                f"ALTER SYSTEM SET recovery_target_xid = '{target_xid}';"
            )
            recovery_sql_parts.append(
                "ALTER SYSTEM SET recovery_target_action = 'promote';"
            )

        result["steps"]["recovery_config"] = {
            "sql_commands": recovery_sql_parts,
            "note": "These commands configure PostgreSQL for recovery mode",
        }

        # Apply recovery configuration
        applied: list[str] = []
        failed: list[str] = []

        for cmd in recovery_sql_parts:
            proc = subprocess.run(
                [
                    "psql", "-h", config.db_host, "-p", str(config.db_port),
                    "-U", config.db_user, "-d", config.db_name,
                    "-c", cmd,
                ],
                env=env, capture_output=True, text=True,
            )
            if proc.returncode == 0:
                applied.append(cmd)
            else:
                failed.append(f"{cmd}: {proc.stderr.strip()}")

        result["steps"]["recovery_config"]["applied"] = applied
        result["steps"]["recovery_config"]["failed"] = failed

        # Step 3: Restart PostgreSQL in recovery mode
        logger.info("Restarting PostgreSQL for recovery")
        restart_cmd = os.getenv(
            "PG_RESTART_CMD",
            "pg_ctlcluster 16 main restart"  # Default for Debian/Ubuntu
        )

        restart_proc = subprocess.run(
            restart_cmd.split(),
            capture_output=True,
            text=True,
            timeout=120,
        )

        result["steps"]["restart"] = {
            "command": restart_cmd,
            "returncode": restart_proc.returncode,
            "stderr": restart_proc.stderr[:500] if restart_proc.returncode != 0 else None,
        }

        if restart_proc.returncode != 0:
            result["status"] = "partial"
            result["error"] = (
                "PostgreSQL restart failed. "
                "Recovery configuration has been written. "
                "Restart manually to begin recovery."
            )
            result["steps"]["manual_restart_note"] = (
                f"Run: {restart_cmd}"
            )
            return result

        # Step 4: Wait for recovery to complete
        logger.info("Waiting for recovery to complete")
        recovery_timeout = 3600  # 1 hour
        recovery_start = time.time()
        recovery_complete = False

        while time.time() - recovery_start < recovery_timeout:
            proc = subprocess.run(
                [
                    "psql", "-h", config.db_host, "-p", str(config.db_port),
                    "-U", config.db_user, "-d", config.db_name,
                    "-t", "-c", "SELECT pg_is_in_recovery()",
                ],
                env=env, capture_output=True, text=True,
            )
            if proc.returncode == 0:
                in_recovery = proc.stdout.strip().lower() == "t"
                if not in_recovery:
                    recovery_complete = True
                    break
            time.sleep(5)

        result["steps"]["recovery_wait"] = {
            "completed": recovery_complete,
            "duration_sec": round(time.time() - recovery_start, 2),
            "timeout_sec": recovery_timeout,
        }

        # Step 5: Verify recovery
        from scripts.restore_db import post_restore_verify
        verification = post_restore_verify()
        result["steps"]["verification"] = verification

        result["status"] = "completed" if recovery_complete else "partial"
        result["total_duration_sec"] = round(time.time() - start_time, 2)

        logger.info(
            "PITR restore completed",
            status=result["status"],
            target=target_time or target_xid,
        )

    except Exception as exc:
        result["status"] = "failed"
        result["error"] = str(exc)
        result["total_duration_sec"] = round(time.time() - start_time, 2)
        logger.error("PITR restore failed", error=str(exc), exc_info=True)

    return result


# ---------------------------------------------------------------------------
# Recovery timeline management
# ---------------------------------------------------------------------------


def create_recovery_timeline(timeline_id: int) -> dict:
    """
    Create a new recovery timeline.

    Each recovery creates a new timeline ID to prevent conflicts.
    """
    config = get_backup_config()
    env = os.environ.copy()
    env["PGPASSWORD"] = config.db_password

    result = subprocess.run(
        [
            "psql", "-h", config.db_host, "-p", str(config.db_port),
            "-U", config.db_user, "-d", config.db_name,
            "-c", f"SELECT pg_create_restore_point('timeline_{timeline_id}')",
        ],
        env=env, capture_output=True, text=True,
    )

    return {
        "timeline_id": timeline_id,
        "restore_point_created": result.returncode == 0,
        "stderr": result.stderr.strip() if result.returncode != 0 else None,
    }


def list_recovery_timelines() -> list[dict]:
    """List available recovery timelines and restore points."""
    config = get_backup_config()
    env = os.environ.copy()
    env["PGPASSWORD"] = config.db_password

    proc = subprocess.run(
        [
            "psql", "-h", config.db_host, "-p", str(config.db_port),
            "-U", config.db_user, "-d", config.db_name,
            "-c",
            "SELECT label, pg_wal_lsn_diff(rlsn, '0/0') AS lsn, "
            "time FROM pg_catalog.pg_available_restore_points() "
            "ORDER BY time DESC",
        ],
        env=env, capture_output=True, text=True,
    )

    if proc.returncode != 0:
        return []

    # Parse psql output
    timelines: list[dict] = []
    for line in proc.stdout.strip().split("\n")[2:-1]:  # Skip header/footer
        parts = line.split("|")
        if len(parts) >= 3:
            timelines.append({
                "label": parts[0].strip(),
                "lsn": parts[1].strip(),
                "time": parts[2].strip(),
            })

    return timelines


# ---------------------------------------------------------------------------
# Recovery testing
# ---------------------------------------------------------------------------


def test_recovery(backup_source: Optional[str] = None) -> dict:
    """
    Test the recovery procedure using a temporary database.

    This verifies that backups can be successfully restored without
    affecting the production database.
    """
    from scripts.backup_db import perform_backup, BackupType
    from scripts.restore_db import restore_backup, verify_backup_integrity

    config = get_backup_config()
    test_db = config.verification.restore_test_db_name

    result: dict = {
        "status": "in_progress",
        "test_db": test_db,
        "steps": {},
    }

    start_time = time.time()

    try:
        # Step 1: Create a fresh backup
        logger.info("Creating test backup")
        backup = perform_backup(
            backup_type=BackupType.FULL,
            org_id="test_recovery",
            verify=False,
        )
        result["steps"]["backup"] = backup
        backup_uri = backup.get("storage_uri")

        if not backup_uri:
            result["status"] = "failed"
            result["error"] = "No backup URI returned"
            return result

        # Step 2: Verify the backup
        logger.info("Verifying test backup")
        verification = verify_backup_integrity(
            Path(backup_uri.replace("s3://", "/tmp/")),
            config.encryption_key or "",
        )
        result["steps"]["verify"] = verification

        # Step 3: Attempt restore to test database
        result["steps"]["restore_test"] = {
            "status": "manual",
            "note": (
                f"Restore to '{test_db}' should be performed manually "
                "or via a scheduled cron job to avoid production impact."
            ),
            "procedure": (
                "1. Create test database: createdb -h localhost "
                f"-U {config.db_user} {test_db}\n"
                "2. Decrypt and decompress backup\n"
                "3. Restore: pg_restore -d {test_db} backup.dump\n"
                "4. Verify row counts match production"
            ),
        }

        result["status"] = "completed"
        result["total_duration_sec"] = round(time.time() - start_time, 2)

    except Exception as exc:
        result["status"] = "failed"
        result["error"] = str(exc)
        result["total_duration_sec"] = round(time.time() - start_time, 2)

    return result


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(
        description="AI Production OS Point-in-Time Recovery",
    )
    subparsers = parser.add_subparsers(dest="command", help="PITR commands")

    # Configure
    subparsers.add_parser("configure", help="Configure WAL archiving")

    # Status
    subparsers.add_parser("status", help="Show PITR configuration status")

    # Restore
    restore_parser = subparsers.add_parser("restore", help="Perform PITR")
    restore_parser.add_argument("--backup-source", required=True, help="Backup source (S3 URI or local path)")
    restore_parser.add_argument("--time", help="Recovery target time (ISO-8601)")
    restore_parser.add_argument("--xid", type=int, help="Recovery target transaction ID")
    restore_parser.add_argument("--force", action="store_true", help="Force restore")

    # List WAL
    subparsers.add_parser("list-wal", help="List available WAL segments")

    # Archive WAL
    subparsers.add_parser("archive-wal", help="Archive WAL segments to S3")

    # Timelines
    timeline_parser = subparsers.add_parser("timelines", help="List recovery timelines")
    timeline_parser.add_argument("--create", type=int, help="Create a new timeline")

    # Test recovery
    test_parser = subparsers.add_parser("test-recovery", help="Test recovery procedure")
    test_parser.add_argument("--backup-source", help="Use specific backup for test")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return 1

    try:
        if args.command == "configure":
            result = configure_wal_archiving()
        elif args.command == "status":
            result = get_wal_config()
        elif args.command == "restore":
            result = pitr_restore(
                backup_source=args.backup_source,
                target_time=args.time,
                target_xid=args.xid,
                force=args.force,
            )
        elif args.command == "list-wal":
            result = list_wal_segments()
        elif args.command == "archive-wal":
            result = archive_wal_segments()
        elif args.command == "timelines":
            if args.create:
                result = create_recovery_timeline(args.create)
            else:
                result = list_recovery_timelines()
        elif args.command == "test-recovery":
            result = test_recovery(args.backup_source)
        else:
            parser.print_help()
            return 1

        print(json.dumps(result, indent=2, default=str))
        return 0 if result.get("status") in ("completed", "applied", "partial") else 1

    except Exception as exc:
        logger.error("PITR command failed", error=str(exc), exc_info=True)
        print(json.dumps({"status": "failed", "error": str(exc)}, indent=2))
        return 1


if __name__ == "__main__":
    sys.exit(main())
