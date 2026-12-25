"""
Backup configuration for AI Production OS.

Defines backup schedules, retention policies, storage settings, and
verification procedures. All settings are overridable via environment
variables.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import timedelta
from enum import Enum
from typing import Optional


# ============================================================================
# Backup types
# ============================================================================


class BackupType(str, Enum):
    FULL = "full"
    INCREMENTAL = "incremental"
    SCHEMA = "schema"


class StorageClass(str, Enum):
    STANDARD = "STANDARD"
    STANDARD_IA = "STANDARD_IA"
    GLACIER = "GLACIER"


# ============================================================================
# Data classes
# ============================================================================


@dataclass(frozen=True)
class BackupSchedule:
    """Defines when each backup type runs."""

    full_cron: str = "0 2 * * *"  # daily at 2 AM UTC
    full_hour_utc: int = 2
    incremental_cron: str = "0 */4 * * *"  # every 4 hours
    schema_cron: str = "0 * * * *"  # every hour


@dataclass(frozen=True)
class RetentionPolicy:
    """How long each backup type is kept."""

    full_days: int = 30
    incremental_days: int = 7
    schema_days: int = 1


@dataclass
class StorageConfig:
    """S3 / local storage configuration for backups."""

    backend: str = "s3"  # "s3" or "local"
    bucket: str = "aios-backups"
    region: str = "us-east-1"
    prefix: str = "backups"
    storage_class: StorageClass = StorageClass.STANDARD
    encryption: str = "AES256"  # S3-side; client-side uses BACKUP_ENCRYPTION_KEY
    kms_key_id: Optional[str] = None
    local_path: str = "/tmp/aios-backups"
    cross_region_replication_target_bucket: Optional[str] = None
    cross_region_replication_target_region: Optional[str] = None

    # S3 lifecycle transitions (days after creation)
    transition_to_ia_days: int = 7
    transition_to_glacier_days: int = 30
    transition_to_deep_archive_days: int = 365

    def storage_uri(self, filename: str) -> str:
        """Build the full storage URI for a backup file."""
        if self.backend == "s3":
            return f"s3://{self.bucket}/{self.prefix}/{filename}"
        return os.path.join(self.local_path, filename)


@dataclass(frozen=True)
class VerificationPolicy:
    """Backup verification settings."""

    daily_integrity_check: bool = True
    weekly_restore_test: bool = True
    restore_test_db_name: str = "aios_backup_verify"
    verify_row_counts: bool = True
    verify_table_count: bool = True


@dataclass
class BackupConfig:
    """Master backup configuration, assembled from environment variables."""

    schedule: BackupSchedule = field(default_factory=BackupSchedule)
    retention: RetentionPolicy = field(default_factory=RetentionPolicy)
    storage: StorageConfig = field(default_factory=StorageConfig)
    verification: VerificationPolicy = field(default_factory=VerificationPolicy)

    # Encryption key (client-side AES-256-GCM)
    encryption_key_env: str = "BACKUP_ENCRYPTION_KEY"
    pg_dump_extra_args: str = ""

    @property
    def encryption_key(self) -> Optional[str]:
        """Read the encryption key from the environment."""
        return os.getenv(self.encryption_key_env)

    @property
    def db_host(self) -> str:
        return os.getenv("DB_HOST", "localhost")

    @property
    def db_port(self) -> int:
        return int(os.getenv("DB_PORT", "5432"))

    @property
    def db_name(self) -> str:
        return os.getenv("DB_NAME", "ai_os")

    @property
    def db_user(self) -> str:
        return os.getenv("DB_USER", "postgres")

    @property
    def db_password(self) -> str:
        return os.getenv("DB_PASSWORD", "postgres")

    @property
    def pg_connection_string(self) -> str:
        return (
            f"postgresql://{self.db_user}:{self.db_password}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}"
        )


# ============================================================================
# Factory
# ============================================================================

_DEFAULT_CONFIG: Optional[BackupConfig] = None


def get_backup_config() -> BackupConfig:
    """Return (and cache) the global backup configuration."""
    global _DEFAULT_CONFIG
    if _DEFAULT_CONFIG is None:
        _DEFAULT_CONFIG = BackupConfig()
    return _DEFAULT_CONFIG


def reset_backup_config() -> None:
    """Reset the cached config (useful in tests)."""
    global _DEFAULT_CONFIG
    _DEFAULT_CONFIG = None
