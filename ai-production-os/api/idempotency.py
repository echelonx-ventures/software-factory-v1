"""
Request deduplication / idempotency key support.

Adds Idempotency-Key header support for POST requests.  If the same key
is received within the TTL window (24h), the cached response is returned
instead of re-executing the handler.

Configuration via environment variables:
- IDEMPOTENCY_ENABLED=True|False
- IDEMPOTENCY_TTL=86400 (24 hours)
- IDEMPOTENCY_REDIS_HOST / IDEMPOTENCY_REDIS_PORT / IDEMPOTENCY_REDIS_DB=3

Applied endpoints:
- POST /projects
- POST /projects/{project_id}/build

Key format: client-provided Idempotency-Key header, or auto-generated
from a hash of (method, path, body).
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from typing import Any, Dict, Optional, Tuple

import redis
import structlog

logger = structlog.get_logger("idempotency")

# ============================================================================
# Configuration
# ============================================================================

IDEMPOTENCY_ENABLED: bool = (
    os.getenv("IDEMPOTENCY_ENABLED", "True").lower() == "true"
)

IDEMPOTENCY_TTL: int = int(os.getenv("IDEMPOTENCY_TTL", "86400"))  # 24h

REDIS_HOST: str = os.getenv(
    "IDEMPOTENCY_REDIS_HOST", os.getenv("REDIS_HOST", "redis")
)
REDIS_PORT: int = int(
    os.getenv("IDEMPOTENCY_REDIS_PORT", os.getenv("REDIS_PORT", "6379"))
)
REDIS_PASSWORD: Optional[str] = os.getenv("REDIS_PASSWORD")
REDIS_DB: int = int(os.getenv("IDEMPOTENCY_REDIS_DB", "3"))

KEY_PREFIX: str = "idem"

# Endpoints where idempotency is enforced
IDEMPOTENT_ENDPOINTS = {
    "POST:/projects",
    "POST:/projects/{project_id}/build",
}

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


def generate_request_hash(method: str, path: str, body: bytes) -> str:
    """
    Generate a deterministic hash from the request to use as an
    auto-generated idempotency key.
    """
    raw = f"{method}:{path}:" + body.decode("utf-8", errors="replace")
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def is_idempotent_endpoint(method: str, path: str) -> bool:
    """Check whether this endpoint should enforce idempotency."""
    key = f"{method}:{path}"
    # Exact match or pattern match with {project_id}
    for ep in IDEMPOTENT_ENDPOINTS:
        if key == ep:
            return True
        # Try replacing UUID-like segments with {project_id}
        import re
        pattern = re.sub(r"\{[^}]+\}", r"[a-f0-9\-]{36}", ep)
        if re.fullmatch(pattern, key):
            return True
    return False


# ============================================================================
# Idempotency storage
# ============================================================================


def store_response(
    key: str,
    status_code: int,
    body: str,
    headers: Optional[Dict[str, str]] = None,
) -> None:
    """Store a response for later replay."""
    if not IDEMPOTENCY_ENABLED:
        return

    data = json.dumps(
        {
            "status_code": status_code,
            "body": body,
            "headers": headers or {},
            "stored_at": time.time(),
        },
        default=str,
    )

    redis_key = f"{KEY_PREFIX}:{key}"
    try:
        client = _client()
        client.setex(redis_key, IDEMPOTENCY_TTL, data)
        logger.info("idempotency_stored", key=key[:16] + "...")
    except (redis.ConnectionError, redis.TimeoutError, redis.RedisError) as exc:
        logger.warning("idempotency_store_failed", error=str(exc))


def get_cached_response(key: str) -> Optional[Dict[str, Any]]:
    """
    Retrieve a cached response for *key*.

    Returns dict with status_code, body, headers -- or None on miss.
    """
    if not IDEMPOTENCY_ENABLED:
        return None

    redis_key = f"{KEY_PREFIX}:{key}"
    try:
        client = _client()
        raw = client.get(redis_key)
        if raw is None:
            return None
        data = json.loads(raw)
        logger.info("idempotency_hit", key=key[:16] + "...")
        return data
    except (redis.ConnectionError, redis.TimeoutError, redis.RedisError) as exc:
        logger.warning("idempotency_get_failed", error=str(exc))
        return None


def check_conflict(key: str, current_body_hash: str) -> Optional[str]:
    """
    Check if a different request body was used with the same key.

    Returns conflict error message if mismatch, None if ok.
    """
    if not IDEMPOTENCY_ENABLED:
        return None

    redis_key = f"{KEY_PREFIX}:{key}:hash"
    try:
        client = _client()
        stored_hash = client.get(redis_key)
        if stored_hash is None:
            # First use of this key -- store the hash
            client.setex(redis_key, IDEMPOTENCY_TTL, current_body_hash)
            return None
        if stored_hash != current_body_hash:
            return (
                "Idempotency key conflict: a previous request with this key "
                "had a different body. Use a new key or the original body."
            )
        return None
    except (redis.ConnectionError, redis.TimeoutError, redis.RedisError):
        return None


# ============================================================================
# Helper: extract body hash
# ============================================================================


def body_hash(body: bytes) -> str:
    """SHA256 hex digest of request body."""
    return hashlib.sha256(body).hexdigest()
