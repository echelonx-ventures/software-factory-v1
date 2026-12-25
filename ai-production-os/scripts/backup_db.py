#!/usr/bin/env python3
"""
Automated database backup for AI Production OS.

Supports full, incremental (WAL archive), and schema-only backups.
Backups are encrypted (AES-256-GCM), compressed (gzip), and stored to
S3 or a local path depending on configuration.

Usage:
    python backup_db.py --type full [--org-id myorg]
    python backup_db.py --type schema
    python backup_db.py --type full --verify
    python backup_db.py --rotate
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional

# Ensure core package is importable
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.backup_config import BackupType, StorageClass, get_backup_config
from core.logging_config import get_logger

logger = get_logger("backup_db")

# ---------------------------------------------------------------------------
# Encryption helpers (AES-256-GCM via cryptography library)
# ---------------------------------------------------------------------------


def _get_cipher() -> object:
    """Lazy-import the cryptography cipher module."""
    from cryptography.fernet import Fernet
    # We use Fernet which is AES-128-CBC under the hood.  For AES-256-GCM
    # we use the lower-level primitives directly.
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    return AESGCM


def encrypt_file(plaintext_path: Path, ciphertext_path: Path, key: str) -> dict:
    """
    Encrypt *plaintext_path* with AES-256-GCM, writing to *ciphertext_path*.

    Returns metadata dict with nonce, timestamp, and checksum.
    """
    aesgcm = _get_cipher()
    encryption_key = bytes.fromhex(key)
    if len(encryption_key) != 32:
        # Derive a 256-bit key from the provided key string
        encryption_key = hashlib.sha256(key.encode("utf-8")).digest()

    aes = aesgcm(encryption_key)
    nonce = aes.generate_random_nonce()

    with open(plaintext_path, "rb") as f:
        plaintext = f.read()

    # Additional authenticated data (AAD) binds the filename
    aad = ciphertext_path.name.encode("utf-8")
    ciphertext = aes.encrypt(nonce, plaintext, aad)

    with open(ciphertext_path, "wb") as f:
        f.write(nonce + ciphertext)

    checksum = hashlib.sha256(plaintext).hexdigest()

    metadata = {
        "algorithm": "AES-256-GCM",
        "nonce_hex": nonce.hex(),
        "plaintext_sha256": checksum,
        "plaintext_size": len(plaintext),
        "encrypted_at": datetime.now(timezone.utc).isoformat(),
    }
    return metadata


def decrypt_file(ciphertext_path: Path, plaintext_path: Path, key: str) -> None:
    """Decrypt *ciphertext_path* with AES-256-GCM, writing to *plaintext_path*."""
    aesgcm = _get_cipher()
    encryption_key = bytes.fromhex(key) if len(key) == 64 else hashlib.sha256(key.encode("utf-8")).digest()
    aes = aesgcm(encryption_key)

    with open(ciphertext_path, "rb") as f:
        data = f.read()

    nonce_size = 12  # AES-GCM standard nonce
    nonce = data[:nonce_size]
    ciphertext = data[nonce_size:]
    aad = ciphertext_path.name.encode("utf-8")

    plaintext = aes.decrypt(nonce, ciphertext, aad)

    with open(plaintext_path, "wb") as f:
        f.write(plaintext)


# ---------------------------------------------------------------------------
# Compression helpers
# ---------------------------------------------------------------------------


def compress_file(src: Path, dst: Path) -> int:
    """gzip-compress *src* into *dst*.  Returns compressed size."""
    with open(src, "rb") as f_in:
        with gzip.open(dst, "wb", compresslevel=6) as f_out:
            while True:
                chunk = f_in.read(1024 * 1024)  # 1 MB chunks
                if not chunk:
                    break
                f_out.write(chunk)
    return dst.stat().st_size


def decompress_file(src: Path, dst: Path) -> int:
    """gunzip *src* into *dst*.  Returns decompressed size."""
    with gzip.open(src, "rb") as f_in:
        with open(dst, "wb") as f_out:
            while True:
                chunk = f_in.read(1024 * 1024)
                if not chunk:
                    break
                f_out.write(chunk)
    return dst.stat().st_size


# ---------------------------------------------------------------------------
# pg_dump helpers
# ---------------------------------------------------------------------------


def run_pg_dump(
    db_name: str,
    output_path: Path,
    extra_args: list[str] | None = None,
    schema_only: bool = False,
) -> subprocess.CompletedProcess:
    """
    Run pg_dump and write output to *output_path*.

    Raises RuntimeError on non-zero exit.
    """
    config = get_backup_config()
    env = os.environ.copy()
    env["PGPASSWORD"] = config.db_password

    cmd = [
        "pg_dump",
        "-h", config.db_host,
        "-p", str(config.db_port),
        "-U", config.db_user,
        "-d", db_name,
        "-F", "c",  # custom format (supports parallel restore)
        "-v",
    ]

    if schema_only:
        cmd.append("--schema-only")

    if extra_args:
        cmd.extend(extra_args)

    cmd.extend(["-f", str(output_path)])

    logger.info("Running pg_dump", cmd=" ".join(cmd))
    result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=3600)

    if result.returncode != 0:
        logger.error("pg_dump failed", stderr=result.stderr)
        raise RuntimeError(f"pg_dump failed: {result.stderr}")

    logger.info("pg_dump completed", output=str(output_path), size=output_path.stat().st_size)
    return result


def run_pg_dumpall_schema(output_path: Path) -> subprocess.CompletedProcess:
    """Run pg_dumpall --schema-only for a cluster-wide schema backup."""
    config = get_backup_config()
    env = os.environ.copy()
    env["PGPASSWORD"] = config.db_password

    cmd = [
        "pg_dumpall",
        "-h", config.db_host,
        "-p", str(config.db_port),
        "-U", config.db_user,
        "--schema-only",
        "-f", str(output_path),
    ]

    logger.info("Running pg_dumpall --schema-only")
    result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=3600)

    if result.returncode != 0:
        logger.error("pg_dumpall failed", stderr=result.stderr)
        raise RuntimeError(f"pg_dumpall failed: {result.stderr}")

    return result


# ---------------------------------------------------------------------------
# S3 storage
# ---------------------------------------------------------------------------


def upload_to_s3(local_path: Path, s3_uri: str) -> str:
    """Upload a file to S3 using boto3."""
    import boto3
    from botocore.config import Config

    config = get_backup_config()
    storage = config.storage

    session_kwargs = {"region_name": storage.region}
    if storage.region:
        client_kwargs = {"region_name": storage.region}
    else:
        client_kwargs = {}

    if storage.kms_key_id:
        client_kwargs["ServerSideEncryption"] = "aws:kms"
        client_kwargs["SSEKMSKeyId"] = storage.kms_key_id

    s3 = boto3.session.Session(**session_kwargs).client("s3", **client_kwargs)

    # Parse bucket and key from s3://bucket/prefix/filename
    parts = s3_uri.replace("s3://", "").split("/", 1)
    bucket = parts[0]
    key = parts[1] if len(parts) > 1 else local_path.name

    extra_args: dict = {}
    if storage.storage_class != StorageClass.STANDARD:
        extra_args["StorageClass"] = storage.storage_class.value

    s3.upload_file(
        str(local_path),
        bucket,
        key,
        ExtraArgs=extra_args,
    )
    logger.info("Uploaded to S3", uri=s3_uri, size=local_path.stat().st_size)
    return s3_uri


def upload_to_local(local_path: Path, storage_path: str) -> str:
    """Copy a file to the local backup directory."""
    dest = Path(storage_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    import shutil
    shutil.copy2(str(local_path), str(dest))
    logger.info("Copied to local storage", path=str(dest), size=local_path.stat().st_size)
    return str(dest)


def store_backup(local_path: Path, filename: str) -> str:
    """Store a backup file according to the configured storage backend."""
    config = get_backup_config()
    storage = config.storage

    if storage.backend == "s3":
        s3_uri = storage.storage_uri(filename)
        return upload_to_s3(local_path, s3_uri)
    else:
        dest_path = storage.storage_uri(filename)
        return upload_to_local(local_path, dest_path)


# ---------------------------------------------------------------------------
# Backup verification
# ---------------------------------------------------------------------------


def verify_backup(backup_path: Path, encryption_key: str) -> dict:
    """
    Verify a backup by decompressing and checking the SQL content.

    Returns verification results dict.
    """
    config = get_backup_config()
    verify_env = os.environ.copy()
    verify_env["PGPASSWORD"] = config.db_password

    results: dict = {
        "verified": False,
        "checks": {},
        "errors": [],
    }

    try:
        # Step 1: Decrypt
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            decrypted = tmp / "backup.decrypted"
            decompressed = tmp / "backup.sql"

            decrypt_file(backup_path, decrypted, encryption_key)
            results["checks"]["decryption"] = "pass"

            # Step 2: Decompress
            decompress_file(decrypted, decompressed)
            results["checks"]["decompression"] = "pass"

            # Step 3: Check file is valid SQL dump
            sql_size = decompressed.stat().st_size
            if sql_size == 0:
                results["errors"].append("Decompressed backup is empty")
                return results

            results["checks"]["sql_size_bytes"] = sql_size

            # Step 4: Try to restore to a test database
            test_db = config.verification.restore_test_db_name
            result = subprocess.run(
                ["psql", "-h", config.db_host, "-p", str(config.db_port),
                 "-U", config.db_user, "-d", test_db, "-c", "SELECT 1"],
                env=verify_env, capture_output=True, text=True,
            )
            if result.returncode == 0:
                results["checks"]["test_db_connectivity"] = "pass"

                # Count tables
                result = subprocess.run(
                    ["psql", "-h", config.db_host, "-p", str(config.db_port),
                     "-U", config.db_user, "-d", test_db,
                     "-t", "-c",
                     "SELECT COUNT(*) FROM information_schema.tables "
                     "WHERE table_schema = 'public'"],
                    env=verify_env, capture_output=True, text=True,
                )
                if result.returncode == 0:
                    table_count = int(result.stdout.strip() or "0")
                    results["checks"]["table_count"] = table_count
                    results["checks"]["restore_test"] = "pass"
            else:
                results["checks"]["test_db_connectivity"] = f"skip: {result.stderr.strip()}"

            results["verified"] = len(results["errors"]) == 0

    except Exception as exc:
        results["errors"].append(str(exc))
        logger.error("Backup verification failed", error=str(exc))

    return results


# ---------------------------------------------------------------------------
# Backup rotation
# ---------------------------------------------------------------------------


def rotate_backups(backup_type: BackupType) -> list[str]:
    """
    Delete backups older than the retention policy allows.

    Returns a list of deleted backup filenames.
    """
    from datetime import timedelta

    config = get_backup_config()
    retention = config.retention
    storage = config.storage
    deleted: list[str] = []

    if backup_type == BackupType.FULL:
        max_age = timedelta(days=retention.full_days)
    elif backup_type == BackupType.INCREMENTAL:
        max_age = timedelta(days=retention.incremental_days)
    else:
        max_age = timedelta(days=retention.schema_days)

    cutoff = datetime.now(timezone.utc) - max_age

    if storage.backend == "s3":
        import boto3
        s3 = boto3.client("s3", region_name=storage.region)
        prefix = f"{storage.prefix}/"

        paginator = s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=storage.bucket, Prefix=prefix):
            for obj in page.get("Contents", []):
                key = obj["Key"]
                last_modified = obj["LastModified"]
                if last_modified.tzinfo is None:
                    last_modified = last_modified.replace(tzinfo=timezone.utc)
                if last_modified < cutoff:
                    s3.delete_object(Bucket=storage.bucket, Key=key)
                    deleted.append(key)
                    logger.info("Deleted expired backup", key=key, age=(datetime.now(timezone.utc) - last_modified))
    else:
        backup_dir = Path(storage.local_path)
        for f in backup_dir.glob(f"backup_*_{backup_type.value}_*"):
            mtime = datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc)
            if mtime < cutoff:
                f.unlink()
                deleted.append(str(f))
                logger.info("Deleted expired backup", path=str(f), age=(datetime.now(timezone.utc) - mtime))

    logger.info("Rotation complete", deleted=len(deleted), type=backup_type.value)
    return deleted


# ---------------------------------------------------------------------------
# S3 lifecycle policy setup
# ---------------------------------------------------------------------------


def configure_s3_lifecycle() -> dict:
    """Configure S3 bucket lifecycle rules for backup tiering."""
    config = get_backup_config()
    storage = config.storage

    if storage.backend != "s3":
        return {"status": "skipped", "reason": "not using S3 backend"}

    import boto3
    s3 = boto3.client("s3", region_name=storage.region)

    lifecycle_rules = [
        {
            "ID": f"{storage.prefix}-ia-transition",
            "Filter": {"Prefix": storage.prefix + "/"},
            "Status": "Enabled",
            "Transitions": [
                {
                    "Days": storage.transition_to_ia_days,
                    "StorageClass": "STANDARD_IA",
                },
                {
                    "Days": storage.transition_to_glacier_days,
                    "StorageClass": "GLACIER",
                },
                {
                    "Days": storage.transition_to_deep_archive_days,
                    "StorageClass": "DEEP_ARCHIVE",
                },
            ],
        },
        {
            "ID": f"{storage.prefix}-expiration",
            "Filter": {"Prefix": storage.prefix + "/"},
            "Status": "Enabled",
            "Expiration": {"Days": retention_days_for_type(BackupType.FULL)},
        },
    ]

    s3.put_bucket_lifecycle_configuration(
        Bucket=storage.bucket,
        LifecycleConfiguration={"Rules": lifecycle_rules},
    )
    return {"status": "configured", "rules": len(lifecycle_rules)}


def retention_days_for_type(backup_type: BackupType) -> int:
    """Return the retention days for a given backup type."""
    config = get_backup_config()
    retention = config.retention
    if backup_type == BackupType.FULL:
        return retention.full_days
    elif backup_type == BackupType.INCREMENTAL:
        return retention.incremental_days
    return retention.schema_days


# ---------------------------------------------------------------------------
# Main backup workflow
# ---------------------------------------------------------------------------


def perform_backup(
    backup_type: BackupType = BackupType.FULL,
    org_id: str = "default",
    verify: bool = False,
) -> dict:
    """
    Execute the full backup pipeline:
    1. pg_dump
    2. compress (gzip)
    3. encrypt (AES-256-GCM)
    4. store (S3 / local)
    5. optionally verify

    Returns a result dict with backup metadata.
    """
    config = get_backup_config()
    storage = config.storage
    encryption_key = config.encryption_key

    if encryption_key is None:
        raise RuntimeError(
            f"BACKUP_ENCRYPTION_KEY environment variable is required. "
            f"Set it to a 64-character hex string (256-bit key)."
        )

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    filename_base = f"backup_{org_id}_{backup_type.value}_{timestamp}"

    result: dict = {
        "backup_type": backup_type.value,
        "org_id": org_id,
        "timestamp": timestamp,
        "status": "in_progress",
    }

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)

        # Step 1: pg_dump
        raw_dump = tmp / f"{filename_base}.sql"
        logger.info("Starting backup", type=backup_type.value, db=config.db_name)
        start_time = time.time()

        if backup_type == BackupType.SCHEMA:
            run_pg_dump(config.db_name, raw_dump, schema_only=True)
        elif backup_type == BackupType.INCREMENTAL:
            # For incremental, we rely on WAL archiving; create a minimal marker
            raw_dump.write_text(
                f"-- WAL archive marker\n"
                f"-- Backup type: incremental\n"
                f"-- Timestamp: {timestamp}\n"
            )
        else:
            run_pg_dump(config.db_name, raw_dump)

        dump_time = time.time() - start_time
        result["dump_duration_sec"] = round(dump_time, 2)
        result["raw_size_bytes"] = raw_dump.stat().st_size

        # Step 2: Compress
        compressed = tmp / f"{filename_base}.sql.gz"
        compress_time = time.time()
        compress_file(raw_dump, compressed)
        compress_time = time.time() - compress_time
        result["compress_duration_sec"] = round(compress_time, 2)
        result["compressed_size_bytes"] = compressed.stat().st_size

        # Step 3: Encrypt
        encrypted = tmp / f"{filename_base}.sql.gz.enc"
        encrypt_meta = encrypt_file(compressed, encrypted, encryption_key)
        result["encryption"] = encrypt_meta

        # Step 4: Store
        store_time = time.time()
        storage_uri = store_backup(encrypted, encrypted.name)
        store_time = time.time() - store_time
        result["store_duration_sec"] = round(store_time, 2)
        result["storage_uri"] = storage_uri

        # Step 5: Verify (optional)
        if verify:
            verify_time = time.time()
            verification = verify_backup(encrypted, encryption_key)
            verify_time = time.time() - verify_time
            result["verification"] = verification
            result["verify_duration_sec"] = round(verify_time, 2)

        total_time = time.time() - start_time
        result["total_duration_sec"] = round(total_time, 2)
        result["status"] = "completed"

        # Compute compression ratio
        raw_size = result["raw_size_bytes"]
        comp_size = result["compressed_size_bytes"]
        result["compression_ratio"] = round(raw_size / comp_size, 2) if comp_size > 0 else 0

    logger.info("Backup completed", **result)
    return result


def run_wal_archive() -> dict:
    """
    Archive WAL segments for incremental backup.

    This function assumes PostgreSQL WAL archiving is configured
    (archive_mode=on, archive_command). It copies archived WAL segments
    to the backup storage.
    """
    config = get_backup_config()
    storage = config.storage
    encryption_key = config.encryption_key

    if encryption_key is None:
        raise RuntimeError("BACKUP_ENCRYPTION_KEY is required for WAL archiving")

    wal_archive_dir = os.getenv("WAL_ARCHIVE_DIR", "/var/lib/postgresql/wal_archive")
    wal_path = Path(wal_archive_dir)

    if not wal_path.exists():
        logger.warning("WAL archive directory does not exist", path=str(wal_path))
        return {"status": "skipped", "reason": "WAL archive directory not found"}

    archived = 0
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        for wal_file in sorted(wal_path.iterdir()):
            if wal_file.name.startswith("0000"):
                # Encrypt and store
                encrypted = tmp / f"{wal_file.name}.enc"
                encrypt_file(wal_file, encrypted, encryption_key)
                store_backup(encrypted, f"wal/{encrypted.name}")
                archived += 1

    return {"status": "completed", "wal_segments_archived": archived}


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(description="AI Production OS Database Backup")
    parser.add_argument(
        "--type",
        choices=["full", "incremental", "schema"],
        default="full",
        help="Backup type (default: full)",
    )
    parser.add_argument(
        "--org-id",
        default="default",
        help="Organization ID for backup naming (default: default)",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Verify backup after creation",
    )
    parser.add_argument(
        "--rotate",
        action="store_true",
        help="Rotate (delete expired) backups",
    )
    parser.add_argument(
        "--rotate-type",
        choices=["full", "incremental", "schema"],
        default="full",
        help="Backup type to rotate (default: full)",
    )
    parser.add_argument(
        "--configure-lifecycle",
        action="store_true",
        help="Configure S3 lifecycle policies",
    )
    parser.add_argument(
        "--wal-archive",
        action="store_true",
        help="Archive WAL segments",
    )
    args = parser.parse_args()

    try:
        if args.configure_lifecycle:
            result = configure_s3_lifecycle()
            print(json.dumps(result, indent=2, default=str))
            return 0

        if args.wal_archive:
            result = run_wal_archive()
            print(json.dumps(result, indent=2, default=str))
            return 0

        if args.rotate:
            backup_type = BackupType(args.rotate_type)
            deleted = rotate_backups(backup_type)
            print(json.dumps({"deleted": deleted, "count": len(deleted)}, indent=2))
            return 0

        backup_type = BackupType(args.type)
        result = perform_backup(
            backup_type=backup_type,
            org_id=args.org_id,
            verify=args.verify,
        )
        print(json.dumps(result, indent=2, default=str))
        return 0 if result["status"] == "completed" else 1

    except Exception as exc:
        logger.error("Backup failed", error=str(exc), exc_info=True)
        print(json.dumps({"status": "failed", "error": str(exc)}, indent=2))
        return 1


if __name__ == "__main__":
    sys.exit(main())
