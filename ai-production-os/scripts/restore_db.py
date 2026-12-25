#!/usr/bin/env python3
"""
Database restore for AI Production OS.

Restores from encrypted, compressed backup files with pre/post-restore
verification and a safety-net backup of the current state.

Usage:
    python restore_db.py --uri s3://bucket/backups/backup_default_full_20240101T020000Z.sql.gz.enc
    python restore_db.py --file /tmp/backup_default_full_20240101T020000Z.sql.gz.enc
    python restore_db.py --file backup.enc --target-time "2024-01-01T01:30:00Z"
    python restore_db.py --file backup.enc --force
"""

from __future__ import annotations

import argparse
import json
import os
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
from scripts.backup_db import (
    decrypt_file,
    decompress_file,
    upload_to_s3,
    upload_to_local,
)

logger = get_logger("restore_db")

# ---------------------------------------------------------------------------
# S3 download helper
# ---------------------------------------------------------------------------


def download_from_s3(s3_uri: str, local_path: Path) -> Path:
    """Download a file from S3 to *local_path*."""
    import boto3

    parts = s3_uri.replace("s3://", "").split("/", 1)
    bucket = parts[0]
    key = parts[1] if len(parts) > 1 else local_path.name

    s3 = boto3.client("s3", region_name=get_backup_config().storage.region)
    s3.download_file(bucket, key, str(local_path))
    logger.info("Downloaded from S3", uri=s3_uri, local=str(local_path), size=local_path.stat().st_size)
    return local_path


def fetch_backup(source: str) -> Path:
    """
    Fetch a backup file to a local temporary path.

    *source* can be an S3 URI or a local file path.
    """
    if source.startswith("s3://"):
        tmp = Path(tempfile.mkdtemp(prefix="restore_"))
        local_path = tmp / Path(source).name
        return download_from_s3(source, local_path)
    else:
        path = Path(source)
        if not path.exists():
            raise FileNotFoundError(f"Backup file not found: {source}")
        return path


# ---------------------------------------------------------------------------
# Pre-restore safety backup
# ---------------------------------------------------------------------------


def safety_backup() -> dict:
    """
    Create a snapshot backup of the current database before restore.

    This provides a safety net in case the restore needs to be rolled back.
    """
    from scripts.backup_db import perform_backup, BackupType

    logger.info("Creating pre-restore safety backup")
    result = perform_backup(
        backup_type=BackupType.FULL,
        org_id="safety_backup",
        verify=False,
    )
    logger.info("Safety backup created", uri=result.get("storage_uri"))
    return result


# ---------------------------------------------------------------------------
# Pre-restore integrity check
# ---------------------------------------------------------------------------


def verify_backup_integrity(backup_path: Path, encryption_key: str) -> dict:
    """
    Verify backup integrity before restore:
    1. Decrypt
    2. Decompress
    3. Check SQL content is valid
    """
    results: dict = {
        "intact": False,
        "checks": {},
        "errors": [],
    }

    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            decrypted = tmp / "backup.decrypted"
            decompressed = tmp / "backup.sql"

            # Decrypt
            decrypt_file(backup_path, decrypted, encryption_key)
            results["checks"]["decryption"] = "pass"

            # Decompress
            decompress_file(decrypted, decompressed)
            results["checks"]["decompression"] = "pass"

            # Verify SQL content
            sql_size = decompressed.stat().st_size
            if sql_size == 0:
                results["errors"].append("Backup is empty after decompression")
                return results

            results["checks"]["sql_size_bytes"] = sql_size

            # Check that it looks like a valid PostgreSQL dump
            with open(decompressed, "rb") as f:
                header = f.read(100)
            if header[:5] in (b"PGDMP", b"POST", b"--"):
                results["checks"]["valid_format"] = "pass"
            else:
                results["checks"]["valid_format"] = f"unknown header: {header[:20]}"

            results["intact"] = len(results["errors"]) == 0

    except Exception as exc:
        results["errors"].append(str(exc))
        logger.error("Integrity check failed", error=str(exc))

    return results


# ---------------------------------------------------------------------------
# Post-restore verification
# ---------------------------------------------------------------------------


def post_restore_verify(expected_tables: int | None = None) -> dict:
    """
    Verify the database after restore:
    1. Count tables
    2. Count rows in key tables
    3. Check critical constraints
    """
    config = get_backup_config()
    env = os.environ.copy()
    env["PGPASSWORD"] = config.db_password

    results: dict = {
        "verified": False,
        "tables": 0,
        "row_counts": {},
        "checks": {},
        "errors": [],
    }

    try:
        # Count tables
        result = subprocess.run(
            [
                "psql", "-h", config.db_host, "-p", str(config.db_port),
                "-U", config.db_user, "-d", config.db_name,
                "-t", "-c",
                "SELECT COUNT(*) FROM information_schema.tables "
                "WHERE table_schema = 'public'",
            ],
            env=env, capture_output=True, text=True,
        )
        if result.returncode != 0:
            results["errors"].append(f"Failed to count tables: {result.stderr.strip()}")
            return results

        table_count = int(result.stdout.strip() or "0")
        results["tables"] = table_count
        results["checks"]["table_count"] = "pass"

        if expected_tables is not None and table_count != expected_tables:
            results["errors"].append(
                f"Expected {expected_tables} tables, found {table_count}"
            )

        # Row counts for key tables
        key_tables = ["projects", "users", "audit_logs", "tasks", "workers"]
        for table in key_tables:
            result = subprocess.run(
                [
                    "psql", "-h", config.db_host, "-p", str(config.db_port),
                    "-U", config.db_user, "-d", config.db_name,
                    "-t", "-c", f"SELECT COUNT(*) FROM {table}",
                ],
                env=env, capture_output=True, text=True,
            )
            if result.returncode == 0:
                count = int(result.stdout.strip() or "0")
                results["row_counts"][table] = count
            else:
                results["row_counts"][table] = "table_not_found"

        # Check critical constraints
        result = subprocess.run(
            [
                "psql", "-h", config.db_host, "-p", str(config.db_port),
                "-U", config.db_user, "-d", config.db_name,
                "-t", "-c",
                "SELECT COUNT(*) FROM information_schema.table_constraints "
                "WHERE constraint_type = 'PRIMARY KEY' "
                "AND table_schema = 'public'",
            ],
            env=env, capture_output=True, text=True,
        )
        if result.returncode == 0:
            pk_count = int(result.stdout.strip() or "0")
            results["checks"]["primary_keys"] = pk_count
            results["checks"]["constraints"] = "pass"

        results["verified"] = len(results["errors"]) == 0

    except Exception as exc:
        results["errors"].append(str(exc))
        logger.error("Post-restore verification failed", error=str(exc))

    return results


# ---------------------------------------------------------------------------
# Restore workflow
# ---------------------------------------------------------------------------


def restore_backup(
    source: str,
    target_time: Optional[str] = None,
    force: bool = False,
    verify_after: bool = True,
    safety_net: bool = True,
) -> dict:
    """
    Full restore pipeline:
    1. Fetch backup (S3 or local)
    2. Verify integrity
    3. Safety backup of current state
    4. Restore to database
    5. Post-restore verification
    """
    config = get_backup_config()
    encryption_key = config.encryption_key

    if encryption_key is None:
        raise RuntimeError(
            "BACKUP_ENCRYPTION_KEY environment variable is required"
        )

    result: dict = {
        "source": source,
        "status": "in_progress",
        "steps": {},
    }

    start_time = time.time()

    try:
        # Step 1: Fetch backup
        logger.info("Fetching backup", source=source)
        fetch_start = time.time()
        backup_path = fetch_backup(source)
        fetch_duration = time.time() - fetch_start
        result["steps"]["fetch"] = {
            "status": "completed",
            "duration_sec": round(fetch_duration, 2),
            "local_path": str(backup_path),
        }

        # Step 2: Verify integrity
        logger.info("Verifying backup integrity")
        verify_start = time.time()
        integrity = verify_backup_integrity(backup_path, encryption_key)
        verify_duration = time.time() - verify_start
        result["steps"]["integrity_check"] = {
            "status": "pass" if integrity["intact"] else "fail",
            "duration_sec": round(verify_duration, 2),
            "details": integrity,
        }

        if not integrity["intact"]:
            result["status"] = "failed"
            result["error"] = "Backup integrity check failed"
            result["integrity_errors"] = integrity["errors"]
            return result

        # Step 3: Safety backup
        if safety_net:
            logger.info("Creating safety backup of current state")
            safety_start = time.time()
            safety = safety_backup()
            safety_duration = time.time() - safety_start
            result["steps"]["safety_backup"] = {
                "status": "completed",
                "duration_sec": round(safety_duration, 2),
                "uri": safety.get("storage_uri"),
            }

        # Step 4: Restore
        logger.info("Restoring backup")
        restore_start = time.time()

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            decrypted = tmp / "backup.decrypted"
            decompressed = tmp / "backup.sql"

            # Decrypt
            decrypt_file(backup_path, decrypted, encryption_key)

            # Decompress
            decompress_file(decrypted, decompressed)

            # Determine restore method
            sql_header = b""
            with open(decompressed, "rb") as f:
                sql_header = f.read(5)

            env = os.environ.copy()
            env["PGPASSWORD"] = config.db_password

            if sql_header == b"PGDMP":
                # Custom format - use pg_restore
                restore_cmd = [
                    "pg_restore",
                    "-h", config.db_host,
                    "-p", str(config.db_port),
                    "-U", config.db_user,
                    "-d", config.db_name,
                    "--no-owner",
                    "--no-privileges",
                    "--if-exists",
                    str(decompressed),
                ]
                if force:
                    restore_cmd.extend(["--clean"])
            else:
                # SQL format - use psql
                if target_time:
                    logger.warning(
                        "PITR requires WAL replay, use pitr.py for "
                        "point-in-time recovery"
                    )

                restore_cmd = [
                    "psql",
                    "-h", config.db_host,
                    "-p", str(config.db_port),
                    "-U", config.db_user,
                    "-d", config.db_name,
                    "-v", "ON_ERROR_STOP=1",
                    "-f", str(decompressed),
                ]

            restore_result = subprocess.run(
                restore_cmd,
                env=env,
                capture_output=True,
                text=True,
                timeout=7200,  # 2 hour timeout
            )

            restore_duration = time.time() - restore_start

            if restore_result.returncode != 0:
                result["status"] = "failed"
                result["steps"]["restore"] = {
                    "status": "failed",
                    "duration_sec": round(restore_duration, 2),
                    "stderr": restore_result.stderr[:1000],
                }
                result["error"] = f"Restore failed: {restore_result.stderr[:500]}"
                return result

            result["steps"]["restore"] = {
                "status": "completed",
                "duration_sec": round(restore_duration, 2),
            }

        # Step 5: Post-restore verification
        if verify_after:
            logger.info("Running post-restore verification")
            post_start = time.time()
            verification = post_restore_verify()
            post_duration = time.time() - post_start
            result["steps"]["post_verify"] = {
                "status": "pass" if verification["verified"] else "fail",
                "duration_sec": round(post_duration, 2),
                "details": verification,
            }

        total_duration = time.time() - start_time
        result["status"] = "completed"
        result["total_duration_sec"] = round(total_duration, 2)

        logger.info("Restore completed", status=result["status"])

    except Exception as exc:
        total_duration = time.time() - start_time
        result["status"] = "failed"
        result["error"] = str(exc)
        result["total_duration_sec"] = round(total_duration, 2)
        logger.error("Restore failed", error=str(exc), exc_info=True)

    return result


# ---------------------------------------------------------------------------
# Point-in-time recovery helper
# ---------------------------------------------------------------------------


def restore_to_point_in_time(
    source: str,
    target_time: str,
    force: bool = False,
) -> dict:
    """
    Restore to a specific point in time using PITR.

    This requires WAL archiving to be enabled. The target_time should be
    in ISO-8601 format (e.g., "2024-01-01T01:30:00Z").
    """
    from scripts.pitr import pitr_restore

    logger.info("Starting PITR restore", target_time=target_time)
    return pitr_restore(
        backup_source=source,
        target_time=target_time,
        force=force,
    )


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(description="AI Production OS Database Restore")
    parser.add_argument(
        "--file",
        help="Local path to backup file",
    )
    parser.add_argument(
        "--uri",
        help="S3 URI of backup file (s3://bucket/path/to/backup.enc)",
    )
    parser.add_argument(
        "--target-time",
        help="ISO-8601 timestamp for point-in-time recovery",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force restore (drop existing objects before restore)",
    )
    parser.add_argument(
        "--no-verify",
        action="store_true",
        help="Skip post-restore verification",
    )
    parser.add_argument(
        "--no-safety-net",
        action="store_true",
        help="Skip pre-restore safety backup",
    )
    args = parser.parse_args()

    source = args.file or args.uri
    if not source:
        print("Error: --file or --uri is required", file=sys.stderr)
        return 1

    try:
        if args.target_time:
            result = restore_to_point_in_time(
                source=source,
                target_time=args.target_time,
                force=args.force,
            )
        else:
            result = restore_backup(
                source=source,
                target_time=args.target_time,
                force=args.force,
                verify_after=not args.no_verify,
                safety_net=not args.no_safety_net,
            )

        print(json.dumps(result, indent=2, default=str))
        return 0 if result["status"] == "completed" else 1

    except Exception as exc:
        logger.error("Restore failed", error=str(exc), exc_info=True)
        print(json.dumps({"status": "failed", "error": str(exc)}, indent=2))
        return 1


if __name__ == "__main__":
    sys.exit(main())
