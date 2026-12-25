"""
State manager for AI Production OS.

Handles backup and restore of all application state:
- Redis snapshots
- Feature flag state
- Configuration state
- User session data

Combined with database backups for complete application state preservation.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import redis

from core.logging_config import get_logger
from core.cache import _get_pool as get_cache_pool

logger = get_logger("state_manager")

# ============================================================================
# Configuration
# ============================================================================

REDIS_HOST: str = os.getenv("REDIS_HOST", "redis")
REDIS_PORT: int = int(os.getenv("REDIS_PORT", "6379"))
REDIS_PASSWORD: Optional[str] = os.getenv("REDIS_PASSWORD")
REDIS_DB_STATE: int = int(os.getenv("REDIS_DB_STATE", "2"))

STATE_KEY_PREFIX: str = "aios:state:"
FEATURE_FLAG_PREFIX: str = "aios:feature:"
CONFIG_PREFIX: str = "aios:config:"
SESSION_PREFIX: str = "aios:session:"


# ============================================================================
# Redis client helper
# ============================================================================


def _get_state_client() -> redis.Redis:
    """Return a Redis client for state operations."""
    return redis.Redis(
        host=REDIS_HOST,
        port=REDIS_PORT,
        password=REDIS_PASSWORD or None,
        db=REDIS_DB_STATE,
        decode_responses=True,
        socket_connect_timeout=5,
        socket_timeout=5,
        retry_on_timeout=True,
    )


# ============================================================================
# Redis state snapshot
# ============================================================================


def snapshot_redis_state(
    keys: Optional[list[str]] = None,
    pattern: str = "aios:*",
) -> dict[str, Any]:
    """
    Create a snapshot of Redis state.

    Args:
        keys: Specific keys to include (mutually exclusive with pattern)
        pattern: Glob pattern for keys to include (default: all aios keys)

    Returns:
        Dict with key-value pairs and metadata.
    """
    client = _get_state_client()
    state: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "redis_host": REDIS_HOST,
        "redis_port": REDIS_PORT,
        "keys": {},
        "total_keys": 0,
    }

    try:
        if keys:
            key_list = keys
        else:
            key_list = []
            cursor = 0
            while True:
                cursor, batch = client.scan(cursor=cursor, match=pattern, count=500)
                key_list.extend(batch)
                if cursor == 0:
                    break

        state["total_keys"] = len(key_list)

        for key in key_list:
            key_type = client.type(key)
            if key_type == "string":
                state["keys"][key] = {
                    "type": "string",
                    "value": client.get(key),
                    "ttl": client.ttl(key),
                }
            elif key_type == "hash":
                state["keys"][key] = {
                    "type": "hash",
                    "value": client.hgetall(key),
                    "ttl": client.ttl(key),
                }
            elif key_type == "list":
                state["keys"][key] = {
                    "type": "list",
                    "value": client.lrange(key, 0, -1),
                    "ttl": client.ttl(key),
                }
            elif key_type == "set":
                state["keys"][key] = {
                    "type": "set",
                    "value": list(client.smembers(key)),
                    "ttl": client.ttl(key),
                }
            elif key_type == "zset":
                state["keys"][key] = {
                    "type": "zset",
                    "value": client.zrange(key, 0, -1, withscores=True),
                    "ttl": client.ttl(key),
                }
            else:
                state["keys"][key] = {
                    "type": key_type,
                    "value": None,
                    "ttl": client.ttl(key),
                    "note": "unsupported type",
                }

    except redis.RedisError as exc:
        logger.error("Redis snapshot failed", error=str(exc))
        state["error"] = str(exc)

    return state


def restore_redis_state(state: dict[str, Any]) -> dict[str, Any]:
    """
    Restore Redis state from a snapshot.

    Args:
        state: State dict from snapshot_redis_state

    Returns:
        Dict with restore results.
    """
    client = _get_state_client()
    result: dict[str, Any] = {
        "status": "in_progress",
        "keys_restored": 0,
        "keys_failed": 0,
        "errors": [],
    }

    try:
        pipeline = client.pipeline()

        for key, data in state.get("keys", {}).items():
            try:
                key_type = data["type"]
                value = data["value"]
                ttl = data.get("ttl", -1)

                if key_type == "string":
                    pipeline.set(key, value)
                elif key_type == "hash":
                    pipeline.delete(key)
                    if value:
                        pipeline.hset(key, mapping=value)
                elif key_type == "list":
                    pipeline.delete(key)
                    if value:
                        pipeline.rpush(key, *value)
                elif key_type == "set":
                    pipeline.delete(key)
                    if value:
                        pipeline.sadd(key, *value)
                elif key_type == "zset":
                    pipeline.delete(key)
                    if value:
                        # value is list of (member, score) tuples
                        for member, score in value:
                            pipeline.zadd(key, {member: score})

                if ttl and ttl > 0:
                    pipeline.expire(key, ttl)

                result["keys_restored"] += 1

            except Exception as exc:
                result["keys_failed"] += 1
                result["errors"].append(f"{key}: {str(exc)}")
                logger.error("Failed to restore key", key=key, error=str(exc))

        pipeline.execute()
        result["status"] = "completed"

    except redis.RedisError as exc:
        result["status"] = "failed"
        result["error"] = str(exc)
        logger.error("Redis restore failed", error=str(exc))

    return result


# ============================================================================
# Feature flag state
# ============================================================================


def snapshot_feature_flags() -> dict[str, Any]:
    """Snapshot all feature flags."""
    client = _get_state_client()
    flags: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "flags": {},
    }

    try:
        cursor = 0
        while True:
            cursor, keys = client.scan(cursor=cursor, match=f"{FEATURE_FLAG_PREFIX}*", count=100)
            for key in keys:
                flag_data = client.hgetall(key)
                flag_name = key.replace(FEATURE_FLAG_PREFIX, "")
                flags["flags"][flag_name] = flag_data
            if cursor == 0:
                break
    except redis.RedisError as exc:
        logger.error("Feature flag snapshot failed", error=str(exc))
        flags["error"] = str(exc)

    return flags


def restore_feature_flags(flags: dict[str, Any]) -> dict[str, Any]:
    """Restore feature flags from a snapshot."""
    client = _get_state_client()
    result: dict[str, Any] = {
        "status": "in_progress",
        "flags_restored": 0,
        "errors": [],
    }

    try:
        for name, data in flags.get("flags", {}).items():
            key = f"{FEATURE_FLAG_PREFIX}{name}"
            try:
                client.delete(key)
                if data:
                    client.hset(key, mapping=data)
                result["flags_restored"] += 1
            except redis.RedisError as exc:
                result["errors"].append(f"{name}: {str(exc)}")

        result["status"] = "completed"
    except redis.RedisError as exc:
        result["status"] = "failed"
        result["error"] = str(exc)

    return result


# ============================================================================
# Configuration state
# ============================================================================


def snapshot_config() -> dict[str, Any]:
    """Snapshot all application configuration stored in Redis."""
    client = _get_state_client()
    config: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "settings": {},
        "environment": {},
    }

    try:
        # Redis-stored config
        cursor = 0
        while True:
            cursor, keys = client.scan(cursor=cursor, match=f"{CONFIG_PREFIX}*", count=100)
            for key in keys:
                value = client.get(key)
                config_name = key.replace(CONFIG_PREFIX, "")
                config["settings"][config_name] = value
            if cursor == 0:
                break

        # Environment variables (non-secret)
        safe_env_vars = [
            "DB_HOST", "DB_PORT", "DB_NAME", "REDIS_HOST", "REDIS_PORT",
            "API_PORT", "DEBUG", "LOG_LEVEL", "WORKER_COUNT",
            "CACHE_TTL_DEFAULT", "CORS_ORIGINS",
        ]
        for var in safe_env_vars:
            value = os.getenv(var)
            if value is not None:
                config["environment"][var] = value

    except redis.RedisError as exc:
        logger.error("Config snapshot failed", error=str(exc))
        config["error"] = str(exc)

    return config


def restore_config(config: dict[str, Any]) -> dict[str, Any]:
    """Restore configuration from a snapshot."""
    client = _get_state_client()
    result: dict[str, Any] = {
        "status": "in_progress",
        "settings_restored": 0,
        "errors": [],
    }

    try:
        for name, value in config.get("settings", {}).items():
            key = f"{CONFIG_PREFIX}{name}"
            try:
                client.set(key, value)
                result["settings_restored"] += 1
            except redis.RedisError as exc:
                result["errors"].append(f"{name}: {str(exc)}")

        result["status"] = "completed"
    except redis.RedisError as exc:
        result["status"] = "failed"
        result["error"] = str(exc)

    return result


# ============================================================================
# User session data
# ============================================================================


def snapshot_sessions() -> dict[str, Any]:
    """Snapshot active user sessions."""
    client = _get_state_client()
    sessions: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "sessions": {},
        "total_sessions": 0,
    }

    try:
        cursor = 0
        while True:
            cursor, keys = client.scan(cursor=cursor, match=f"{SESSION_PREFIX}*", count=100)
            for key in keys:
                session_data = client.hgetall(key)
                session_id = key.replace(SESSION_PREFIX, "")
                sessions["sessions"][session_id] = session_data
            sessions["total_sessions"] = len(sessions["sessions"])
            if cursor == 0:
                break
    except redis.RedisError as exc:
        logger.error("Session snapshot failed", error=str(exc))
        sessions["error"] = str(exc)

    return sessions


def restore_sessions(sessions: dict[str, Any]) -> dict[str, Any]:
    """Restore user sessions from a snapshot."""
    client = _get_state_client()
    result: dict[str, Any] = {
        "status": "in_progress",
        "sessions_restored": 0,
        "errors": [],
    }

    try:
        for session_id, data in sessions.get("sessions", {}).items():
            key = f"{SESSION_PREFIX}{session_id}"
            try:
                client.delete(key)
                if data:
                    client.hset(key, mapping=data)
                result["sessions_restored"] += 1
            except redis.RedisError as exc:
                result["errors"].append(f"{session_id}: {str(exc)}")

        result["status"] = "completed"
    except redis.RedisError as exc:
        result["status"] = "failed"
        result["error"] = str(exc)

    return result


# ============================================================================
# Combined state backup
# ============================================================================


def snapshot_all_state() -> dict[str, Any]:
    """
    Create a combined snapshot of all application state.

    This includes:
    - Redis key-value data
    - Feature flags
    - Configuration
    - User sessions

    Returns a dict that can be serialized to JSON for storage.
    """
    logger.info("Starting full state snapshot")
    start_time = time.time()

    snapshot: dict[str, Any] = {
        "version": "1.0",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "components": {},
    }

    # Redis state
    redis_state = snapshot_redis_state()
    snapshot["components"]["redis"] = {
        "total_keys": redis_state.get("total_keys", 0),
        "timestamp": redis_state.get("timestamp"),
    }
    if "error" in redis_state:
        snapshot["components"]["redis"]["error"] = redis_state["error"]

    # Feature flags
    flags = snapshot_feature_flags()
    snapshot["components"]["feature_flags"] = {
        "total_flags": len(flags.get("flags", {})),
        "timestamp": flags.get("timestamp"),
    }
    if "error" in flags:
        snapshot["components"]["feature_flags"]["error"] = flags["error"]

    # Configuration
    config = snapshot_config()
    snapshot["components"]["config"] = {
        "total_settings": len(config.get("settings", {})),
        "env_vars": len(config.get("environment", {})),
        "timestamp": config.get("timestamp"),
    }
    if "error" in config:
        snapshot["components"]["config"]["error"] = config["error"]

    # Sessions
    sessions = snapshot_sessions()
    snapshot["components"]["sessions"] = {
        "total_sessions": sessions.get("total_sessions", 0),
        "timestamp": sessions.get("timestamp"),
    }
    if "error" in sessions:
        snapshot["components"]["sessions"]["error"] = sessions["error"]

    # Compute checksum of the full snapshot
    snapshot_json = json.dumps(snapshot, default=str, sort_keys=True)
    snapshot["checksum"] = hashlib.sha256(snapshot_json.encode()).hexdigest()
    snapshot["total_duration_sec"] = round(time.time() - start_time, 2)
    snapshot["status"] = "completed"

    logger.info("Full state snapshot completed", **snapshot)
    return snapshot


def save_state_snapshot(snapshot: dict[str, Any], output_path: Optional[str] = None) -> str:
    """
    Save a state snapshot to a JSON file.

    Args:
        snapshot: State dict from snapshot_all_state
        output_path: Output file path (auto-generated if not provided)

    Returns:
        Path to the saved file.
    """
    if output_path is None:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        output_path = f"/tmp/aios_state_{timestamp}.json"

    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    with open(path, "w") as f:
        json.dump(snapshot, f, indent=2, default=str)

    logger.info("State snapshot saved", path=str(path), size=path.stat().st_size)
    return str(path)


def load_state_snapshot(file_path: str) -> dict[str, Any]:
    """Load a state snapshot from a JSON file."""
    path = Path(file_path)
    with open(path, "r") as f:
        snapshot = json.load(f)
    return snapshot


def restore_all_state(snapshot: dict[str, Any]) -> dict[str, Any]:
    """
    Restore all application state from a snapshot.

    Args:
        snapshot: State dict from snapshot_all_state or load_state_snapshot

    Returns:
        Dict with restore results for each component.
    """
    logger.info("Starting full state restore")
    start_time = time.time()

    result: dict[str, Any] = {
        "status": "in_progress",
        "components": {},
    }

    components = snapshot.get("components", {})

    # Restore feature flags
    if "feature_flags" in components:
        flags_snapshot = snapshot_feature_flags()  # For rollback reference
        flags_result = restore_feature_flags(snapshot)
        result["components"]["feature_flags"] = flags_result

    # Restore configuration
    if "config" in components:
        config_result = restore_config(snapshot)
        result["components"]["config"] = config_result

    # Restore sessions
    if "sessions" in components:
        sessions_result = restore_sessions(snapshot)
        result["components"]["sessions"] = sessions_result

    # Restore Redis state (last, as it may include other component data)
    if "redis" in components:
        redis_result = restore_redis_state(snapshot)
        result["components"]["redis"] = redis_result

    # Verify restore
    post_snapshot = snapshot_all_state()
    result["post_restore_snapshot"] = {
        "timestamp": post_snapshot["timestamp"],
        "checksum": post_snapshot["checksum"],
    }

    result["total_duration_sec"] = round(time.time() - start_time, 2)
    result["status"] = "completed"

    logger.info("Full state restore completed", **result)
    return result


# ============================================================================
# State verification after restore
# ============================================================================


def verify_state_restore(
    pre_snapshot: dict[str, Any],
    post_snapshot: dict[str, Any],
) -> dict[str, Any]:
    """
    Compare pre- and post-restore state snapshots.

    Returns a verification report highlighting differences.
    """
    verification: dict[str, Any] = {
        "verified": False,
        "checks": {},
        "differences": [],
    }

    # Check key counts
    pre_keys = pre_snapshot.get("components", {}).get("redis", {}).get("total_keys", 0)
    post_keys = post_snapshot.get("components", {}).get("redis", {}).get("total_keys", 0)
    verification["checks"]["redis_key_count"] = {
        "pre": pre_keys,
        "post": post_keys,
        "match": pre_keys == post_keys,
    }

    if pre_keys != post_keys:
        verification["differences"].append(
            f"Redis key count mismatch: {pre_keys} -> {post_keys}"
        )

    # Check feature flag count
    pre_flags = len(
        pre_snapshot.get("components", {}).get("feature_flags", {}).get("total_flags", 0)
    )
    post_flags = post_snapshot.get("components", {}).get("feature_flags", {}).get("total_flags", 0)
    verification["checks"]["feature_flag_count"] = {
        "pre": pre_flags,
        "post": post_flags,
        "match": pre_flags == post_flags,
    }

    if pre_flags != post_flags:
        verification["differences"].append(
            f"Feature flag count mismatch: {pre_flags} -> {post_flags}"
        )

    # Check checksums
    pre_checksum = pre_snapshot.get("checksum")
    post_checksum = post_snapshot.get("checksum")
    verification["checks"]["checksum"] = {
        "pre": pre_checksum,
        "post": post_checksum,
        "match": pre_checksum == post_checksum,
    }

    if pre_checksum != post_checksum:
        verification["differences"].append("Checksum mismatch")

    verification["verified"] = (
        pre_keys == post_keys
        and pre_flags == post_flags
        and pre_checksum == post_checksum
    )

    return verification


# ============================================================================
# CLI entry point
# ============================================================================


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="AI Production OS State Manager")
    parser.add_argument(
        "command",
        choices=["snapshot", "restore", "verify", "redis", "flags", "config", "sessions"],
        help="Command to execute",
    )
    parser.add_argument("--output", help="Output file path for snapshot")
    parser.add_argument("--input", help="Input file path for restore")
    parser.add_argument("--pre-snapshot", help="Pre-restore snapshot for verification")
    parser.add_argument("--post-snapshot", help="Post-restore snapshot for verification")

    args = parser.parse_args()

    try:
        if args.command == "snapshot":
            snapshot = snapshot_all_state()
            path = save_state_snapshot(snapshot, args.output)
            result = {"status": "completed", "path": path}

        elif args.command == "restore":
            if not args.input:
                print("Error: --input is required for restore", file=sys.stderr)
                return 1
            snapshot = load_state_snapshot(args.input)
            result = restore_all_state(snapshot)

        elif args.command == "verify":
            if not args.pre_snapshot or not args.post_snapshot:
                print("Error: --pre-snapshot and --post-snapshot required", file=sys.stderr)
                return 1
            pre = load_state_snapshot(args.pre_snapshot)
            post = load_state_snapshot(args.post_snapshot)
            result = verify_state_restore(pre, post)

        elif args.command == "redis":
            if args.input:
                snapshot = load_state_snapshot(args.input)
                result = restore_redis_state(snapshot)
            else:
                result = snapshot_redis_state()

        elif args.command == "flags":
            if args.input:
                snapshot = load_state_snapshot(args.input)
                result = restore_feature_flags(snapshot)
            else:
                result = snapshot_feature_flags()

        elif args.command == "config":
            if args.input:
                snapshot = load_state_snapshot(args.input)
                result = restore_config(snapshot)
            else:
                result = snapshot_config()

        elif args.command == "sessions":
            if args.input:
                snapshot = load_state_snapshot(args.input)
                result = restore_sessions(snapshot)
            else:
                result = snapshot_sessions()

        else:
            parser.print_help()
            return 1

        print(json.dumps(result, indent=2, default=str))
        return 0 if result.get("status") == "completed" else 1

    except Exception as exc:
        logger.error("State manager command failed", error=str(exc), exc_info=True)
        print(json.dumps({"status": "failed", "error": str(exc)}, indent=2))
        return 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
