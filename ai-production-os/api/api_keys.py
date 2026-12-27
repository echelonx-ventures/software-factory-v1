"""
API key management for machine-to-machine authentication.

Features:
- Generate/revoke API keys per org
- Key format: ``sk_factory_<random>`` (48 chars total)
- Keys stored as SHA256 hash (never plaintext)
- Key permissions: read, write, admin scopes
- Redis-backed storage

Endpoints (to be mounted as sub-router):
- POST   /api-keys              - create new key
- GET    /api-keys              - list keys (masked)
- DELETE /api-keys/{id}         - revoke key

Configuration via environment variables:
- API_KEYS_ENABLED=True|False
- API_KEYS_REDIS_DB=4
"""

from __future__ import annotations

import hashlib
import os
import secrets
import time
from typing import Any, Dict, List, Optional, Tuple

import redis
import structlog

logger = structlog.get_logger("api_keys")

# ============================================================================
# Configuration
# ============================================================================

API_KEYS_ENABLED: bool = (
    os.getenv("API_KEYS_ENABLED", "True").lower() == "true"
)

REDIS_HOST: str = os.getenv(
    "API_KEYS_REDIS_HOST", os.getenv("REDIS_HOST", "redis")
)
REDIS_PORT: int = int(
    os.getenv("API_KEYS_REDIS_PORT", os.getenv("REDIS_PORT", "6379"))
)
REDIS_PASSWORD: Optional[str] = os.getenv("REDIS_PASSWORD")
REDIS_DB: int = int(os.getenv("API_KEYS_REDIS_DB", "4"))

KEY_PREFIX: str = "apikey"
KEY_FORMAT_PREFIX: str = "sk_factory_"
KEY_LENGTH: int = 48  # Total key length (prefix + random)

# Scopes
VALID_SCOPES = {"read", "write", "admin"}


# ============================================================================
# Redis connection pool
# ============================================================================

_pool: Optional[redis.ConnectionPool] = None


def _get_pool() -> redis.ConnectionPool:
    global _pool
    if _pool is None:
        _pool = redis.ConnectionPool(
            host=REDIS_HOST,
            port=REDIS_PORT,
            password=REDIS_PASSWORD or None,
            db=REDIS_DB,
            decode_responses=True,
            max_connections=20,
            socket_connect_timeout=2,
            socket_timeout=2,
            retry_on_timeout=True,
            health_check_interval=30,
        )
    return _pool


def _client() -> redis.Redis:
    return redis.Redis(connection_pool=_get_pool())


# ============================================================================
# Key generation
# ============================================================================


def generate_key() -> str:
    """
    Generate a new API key in the format ``sk_factory_<random>``.
    Total length is KEY_LENGTH characters.
    """
    prefix_len = len(KEY_FORMAT_PREFIX)
    random_len = KEY_LENGTH - prefix_len
    random_part = secrets.token_hex(random_len // 2)
    return KEY_FORMAT_PREFIX + random_part[:random_len]


def hash_key(key: str) -> str:
    """Hash an API key with SHA256 (never store plaintext)."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def mask_key(key: str) -> str:
    """
    Mask a key for display: ``sk_factory_****...abc123``
    Shows last 6 chars.
    """
    if len(key) <= 10:
        return "****"
    prefix = key[: len(KEY_FORMAT_PREFIX)]
    suffix = key[-6:]
    return f"{prefix}{'*' * (len(key) - len(prefix) - 6)}{suffix}"


# ============================================================================
# Key CRUD operations
# ============================================================================


def store_key(
    key_id: str,
    key_hash: str,
    org_id: str,
    scopes: List[str],
    name: str = "",
    ttl: Optional[int] = None,
) -> bool:
    """
    Store a hashed API key in Redis.

    Args:
        key_id: unique identifier for the key
        key_hash: SHA256 hash of the raw key
        org_id: owning organization
        scopes: list of permission scopes (read, write, admin)
        name: human-readable key name
        ttl: optional TTL in seconds (None = never expire)
    """
    redis_key = f"{KEY_PREFIX}:{key_id}"
    data = {
        "key_hash": key_hash,
        "org_id": org_id,
        "scopes": ",".join(sorted(scopes)),
        "name": name,
        "created_at": str(time.time()),
        "last_used": "",
    }

    try:
        client = _client()
        client.hset(redis_key, mapping={k: str(v) for k, v in data.items()})
        if ttl:
            client.expire(redis_key, ttl)
        logger.info("api_key_stored", key_id=key_id, org_id=org_id)
        return True
    except (redis.ConnectionError, redis.TimeoutError, redis.RedisError) as exc:
        logger.error("api_key_store_failed", error=str(exc))
        return False


def authenticate(key: str) -> Optional[Dict[str, Any]]:
    """
    Authenticate a request using an API key.

    Looks up the hashed key, returns key metadata if valid, None otherwise.

    Args:
        key: the raw API key (sk_factory_...)

    Returns:
        Dict with org_id, scopes, key_id -- or None on failure.
    """
    if not API_KEYS_ENABLED:
        return None

    key_hash = hash_key(key)

    # We need to find which key_id matches this hash.
    # Scan all keys and check hash -- this is O(n) but acceptable
    # for reasonable key counts.  For large-scale, use a reverse index.
    try:
        client = _client()
        pattern = f"{KEY_PREFIX}:*"
        cursor = 0
        while True:
            cursor, keys = client.scan(cursor=cursor, match=pattern, count=100)
            for k in keys:
                stored_hash = client.hget(k, "key_hash")
                if stored_hash == key_hash:
                    # Update last_used
                    client.hset(k, "last_used", str(time.time()))
                    return {
                        "key_id": k.split(":", 1)[-1],
                        "org_id": client.hget(k, "org_id"),
                        "scopes": client.hget(k, "scopes", "").split(","),
                        "name": client.hget(k, "name", ""),
                    }
            if cursor == 0:
                break
        return None
    except (redis.ConnectionError, redis.TimeoutError, redis.RedisError) as exc:
        logger.error("api_key_auth_failed", error=str(exc))
        return None


def create_key(
    org_id: str,
    scopes: List[str],
    name: str = "",
    ttl: Optional[int] = None,
) -> Optional[Tuple[str, Dict[str, Any]]]:
    """
    Create a new API key for *org_id*.

    Returns (raw_key, metadata) or None on error.
    The raw key is returned ONCE at creation time -- it is not stored.
    """
    valid = [s for s in scopes if s in VALID_SCOPES]
    if not valid:
        valid = ["read"]

    key_id = secrets.token_hex(8)
    raw_key = generate_key()
    key_hash = hash_key(raw_key)

    if store_key(key_id, key_hash, org_id, valid, name, ttl):
        metadata = {
            "id": key_id,
            "org_id": org_id,
            "scopes": valid,
            "name": name,
            "masked": mask_key(raw_key),
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        return raw_key, metadata
    return None


def list_keys(org_id: str) -> List[Dict[str, Any]]:
    """
    List all keys for an org (masked, never the raw key).
    """
    result = []
    try:
        client = _client()
        pattern = f"{KEY_PREFIX}:*"
        cursor = 0
        while True:
            cursor, keys = client.scan(cursor=cursor, match=pattern, count=100)
            for k in keys:
                data = client.hgetall(k)
                if data.get("org_id") == org_id:
                    key_id = k.split(":", 1)[-1]
                    result.append({
                        "id": key_id,
                        "org_id": org_id,
                        "scopes": data.get("scopes", "").split(","),
                        "name": data.get("name", ""),
                        "created_at": data.get("created_at", ""),
                        "last_used": data.get("last_used", ""),
                    })
            if cursor == 0:
                break
        return result
    except (redis.ConnectionError, redis.TimeoutError, redis.RedisError) as exc:
        logger.error("api_key_list_failed", error=str(exc))
        return result


def revoke_key(key_id: str) -> bool:
    """
    Revoke (delete) an API key by its ID.
    """
    redis_key = f"{KEY_PREFIX}:{key_id}"
    try:
        client = _client()
        deleted = client.delete(redis_key)
        if deleted:
            logger.info("api_key_revoked", key_id=key_id)
        return deleted > 0
    except (redis.ConnectionError, redis.TimeoutError, redis.RedisError) as exc:
        logger.error("api_key_revoke_failed", error=str(exc))
        return False


def check_scopes(key_scopes: List[str], required: str) -> bool:
    """
    Check if *key_scopes* includes *required* scope.

    Scopes hierarchy: admin > write > read
    """
    if "admin" in key_scopes:
        return True
    if required == "read" and ("write" in key_scopes or "read" in key_scopes):
        return True
    if required == "write" and "write" in key_scopes:
        return True
    return required in key_scopes
