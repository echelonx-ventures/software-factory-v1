"""
Redis-based caching layer for AI Production OS.

Provides connection pooling, cache-aside pattern, pipeline operations,
and hit/miss/eviction statistics. All cache failures are graceful --
they fall through to the underlying data source.

Configuration via environment variables:
- REDIS_HOST / REDIS_PORT / REDIS_PASSWORD  (connection)
- CACHE_TTL_DEFAULT=3600
- CACHE_TTL_DASHBOARD=300
- CACHE_TTL_PROJECT_LIST=60
- CACHE_TTL_METRICS=600
- CACHE_MAX_MEMORY=256mb
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import threading
from typing import Any, Callable, Dict, List, Optional

import redis


# ============================================================================
# Configuration
# ============================================================================

CACHE_TTL_DEFAULT: int = int(os.getenv("CACHE_TTL_DEFAULT", "3600"))
CACHE_TTL_DASHBOARD: int = int(os.getenv("CACHE_TTL_DASHBOARD", "300"))
CACHE_TTL_PROJECT_LIST: int = int(os.getenv("CACHE_TTL_PROJECT_LIST", "60"))
CACHE_TTL_METRICS: int = int(os.getenv("CACHE_TTL_METRICS", "600"))

CACHE_MAX_MEMORY: str = os.getenv("CACHE_MAX_MEMORY", "256mb")

REDIS_HOST: str = os.getenv("REDIS_HOST", "redis")
REDIS_PORT: int = int(os.getenv("REDIS_PORT", "6379"))
REDIS_PASSWORD: Optional[str] = os.getenv("REDIS_PASSWORD")
REDIS_DB: int = int(os.getenv("REDIS_DB", "1"))  # Use separate DB for cache
REDIS_CONNECT_TIMEOUT: int = int(os.getenv("REDIS_CONNECT_TIMEOUT", "3"))
REDIS_SOCKET_TIMEOUT: int = int(os.getenv("REDIS_SOCKET_TIMEOUT", "3"))

# Key prefix for namespacing
CACHE_KEY_PREFIX: str = os.getenv("CACHE_KEY_PREFIX", "aios")

# ============================================================================
# Statistics tracking (thread-safe in-memory counters)
# ============================================================================


class _CacheStats:
    """Thread-safe cache hit/miss/eviction counters."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.hits: int = 0
        self.misses: int = 0
        self.sets: int = 0
        self.deletes: int = 0
        self.errors: int = 0
        self.evictions: int = 0

    def record_hit(self) -> None:
        with self._lock:
            self.hits += 1

    def record_miss(self) -> None:
        with self._lock:
            self.misses += 1

    def record_set(self) -> None:
        with self._lock:
            self.sets += 1

    def record_delete(self) -> None:
        with self._lock:
            self.deletes += 1

    def record_error(self) -> None:
        with self._lock:
            self.errors += 1

    def record_eviction(self) -> None:
        with self._lock:
            self.evictions += 1

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            total = self.hits + self.misses
            return {
                "hits": self.hits,
                "misses": self.misses,
                "sets": self.sets,
                "deletes": self.deletes,
                "errors": self.errors,
                "evictions": self.evictions,
                "hit_rate": round(self.hits / total * 100, 2) if total > 0 else 0.0,
            }


# Singleton stats instance
_cache_stats = _CacheStats()


# ============================================================================
# Redis connection pool
# ============================================================================

_pool: Optional[redis.ConnectionPool] = None


def _get_pool() -> redis.ConnectionPool:
    """Return (or create) a shared Redis connection pool."""
    global _pool
    if _pool is None:
        _pool = redis.ConnectionPool(
            host=REDIS_HOST,
            port=REDIS_PORT,
            password=REDIS_PASSWORD or None,
            db=REDIS_DB,
            decode_responses=True,
            max_connections=int(os.getenv("REDIS_MAX_CONNECTIONS", "50")),
            socket_connect_timeout=REDIS_CONNECT_TIMEOUT,
            socket_timeout=REDIS_SOCKET_TIMEOUT,
            retry_on_timeout=True,
            health_check_interval=30,
        )
    return _pool


def _get_client() -> redis.Redis:
    """Return a Redis client using the shared pool."""
    return redis.Redis(connection_pool=_get_pool())


# ============================================================================
# Key generation
# ============================================================================


def cache_key(prefix: str, *args: Any) -> str:
    """
    Generate a deterministic cache key from *prefix* and positional *args*.

    The key format is ``{prefix}:{sha256_hash}`` where the hash is derived
    from the JSON-serialised representation of *args*.  This keeps keys
    short and URL-safe while guaranteeing uniqueness for different argument
    combinations.
    """
    raw = json.dumps([prefix, list(args)], sort_keys=True, default=str)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    return f"{CACHE_KEY_PREFIX}:{prefix}:{digest}"


def cache_key_raw(prefix: str, *parts: str) -> str:
    """
    Generate a human-readable cache key without hashing.

    Useful for pattern-based invalidation (``invalidate_pattern``).

    Example::

        cache_key_raw("project:list", "org-123", "active", "0")
        # -> "aios:project:list:org-123:active:0"
    """
    segments = [str(p) for p in parts]
    return f"{CACHE_KEY_PREFIX}:{prefix}:{':'.join(segments)}"


# ============================================================================
# Core operations
# ============================================================================


def get(key: str) -> Optional[Any]:
    """
    Retrieve a value from the cache.

    Returns ``None`` on miss **or** on any connection error (graceful
    degradation -- the caller should fall through to the DB).
    """
    try:
        client = _get_client()
        raw = client.get(key)
        if raw is None:
            _cache_stats.record_miss()
            return None
        _cache_stats.record_hit()
        return json.loads(raw)
    except (redis.ConnectionError, redis.TimeoutError, redis.RedisError) as exc:
        _cache_stats.record_error()
        return None


def set(key: str, value: Any, ttl: int = CACHE_TTL_DEFAULT) -> bool:
    """
    Store *value* in the cache with *ttl* seconds.

    Returns ``True`` on success, ``False`` on error (graceful degradation).
    """
    try:
        client = _get_client()
        client.setex(key, ttl, json.dumps(value, default=str))
        _cache_stats.record_set()
        return True
    except (redis.ConnectionError, redis.TimeoutError, redis.RedisError) as exc:
        _cache_stats.record_error()
        return False


def delete(key: str) -> bool:
    """
    Invalidate a single cache key.

    Returns ``True`` if the key was removed, ``False`` otherwise.
    """
    try:
        client = _get_client()
        result = client.delete(key)
        _cache_stats.record_delete()
        return result > 0
    except (redis.ConnectionError, redis.TimeoutError, redis.RedisError):
        _cache_stats.record_error()
        return False


def invalidate_pattern(pattern: str) -> int:
    """
    Invalidate all keys matching *pattern* (Redis glob-style).

    Uses ``SCAN`` to avoid blocking the Redis server with ``KEYS``.
    Returns the number of keys removed.

    Example::

        invalidate_pattern("aios:project:list:*")
    """
    removed = 0
    try:
        client = _get_client()
        full_pattern = f"{CACHE_KEY_PREFIX}:{pattern}"
        cursor = 0
        while True:
            cursor, keys = client.scan(cursor=cursor, match=full_pattern, count=100)
            if keys:
                client.delete(*keys)
                removed += len(keys)
            if cursor == 0:
                break
        if removed > 0:
            _cache_stats.record_eviction()
        return removed
    except (redis.ConnectionError, redis.TimeoutError, redis.RedisError):
        _cache_stats.record_error()
        return removed


def get_or_set(
    key: str,
    factory_fn: Callable[[], Any],
    ttl: int = CACHE_TTL_DEFAULT,
) -> Any:
    """
    Cache-aside pattern: return the cached value or call *factory_fn* to
    compute it, then cache the result for *ttl* seconds.

    If the cache is unavailable the factory function is always called
    (graceful degradation).
    """
    cached = get(key)
    if cached is not None:
        return cached

    # Cache miss -- call the factory
    value = factory_fn()

    # Best-effort store in cache
    set(key, value, ttl=ttl)

    return value


async def get_or_set_async(
    key: str,
    factory_fn: Callable[[], Any],
    ttl: int = CACHE_TTL_DEFAULT,
) -> Any:
    """
    Async variant of :func:`get_or_set`.

    *factory_fn* may be a regular function or a coroutine.  If it is a
    coroutine it will be awaited.
    """
    cached = get(key)
    if cached is not None:
        return cached

    # Cache miss -- call the factory
    import asyncio
    if asyncio.iscoroutinefunction(factory_fn):
        value = await factory_fn()
    else:
        value = factory_fn()

    set(key, value, ttl=ttl)
    return value


def multi_get(keys: List[str]) -> Dict[str, Any]:
    """
    Pipeline-get multiple keys at once.

    Returns a dict mapping each key to its cached value (or ``None`` on miss).
    """
    if not keys:
        return {}

    try:
        client = _get_client()
        pipe = client.pipeline()
        for k in keys:
            pipe.get(k)
        raw_values = pipe.execute()

        result: Dict[str, Any] = {}
        for k, raw in zip(keys, raw_values):
            if raw is None:
                _cache_stats.record_miss()
                result[k] = None
            else:
                _cache_stats.record_hit()
                result[k] = json.loads(raw)
        return result
    except (redis.ConnectionError, redis.TimeoutError, redis.RedisError):
        _cache_stats.record_error()
        # Return None for every requested key
        return {k: None for k in keys}


def multi_set(pairs: Dict[str, Any], ttl: int = CACHE_TTL_DEFAULT) -> bool:
    """
    Pipeline-set multiple key-value pairs at once.
    """
    if not pairs:
        return True

    try:
        client = _get_client()
        pipe = client.pipeline()
        for k, v in pairs.items():
            pipe.setex(k, ttl, json.dumps(v, default=str))
        pipe.execute()
        _cache_stats.record_set()
        return True
    except (redis.ConnectionError, redis.TimeoutError, redis.RedisError):
        _cache_stats.record_error()
        return False


def stats() -> Dict[str, Any]:
    """
    Return cache hit/miss/eviction statistics plus Redis ``INFO`` summary.
    """
    local = _cache_stats.snapshot()

    # Attempt to get Redis server info
    try:
        client = _get_client()
        info = client.info("memory")
        local["redis_memory_used"] = info.get("used_memory_human", "unknown")
        local["redis_connected_clients"] = client.info("clients").get(
            "connected_clients", 0
        )
    except (redis.ConnectionError, redis.TimeoutError, redis.RedisError):
        local["redis_memory_used"] = "unavailable"
        local["redis_connected_clients"] = 0

    return local


def health_check() -> bool:
    """Ping Redis to verify connectivity."""
    try:
        client = _get_client()
        return client.ping()
    except (redis.ConnectionError, redis.TimeoutError, redis.RedisError):
        return False


def clear_all() -> bool:
    """
    Flush all cache keys (scoped to the key prefix namespace).

    Uses ``SCAN`` + ``DELETE`` to avoid blocking the server.
    """
    try:
        client = _get_client()
        pattern = f"{CACHE_KEY_PREFIX}:*"
        cursor = 0
        removed = 0
        while True:
            cursor, keys = client.scan(cursor=cursor, match=pattern, count=500)
            if keys:
                client.delete(*keys)
                removed += len(keys)
            if cursor == 0:
                break
        _cache_stats.record_eviction()
        return removed > 0
    except (redis.ConnectionError, redis.TimeoutError, redis.RedisError):
        _cache_stats.record_error()
        return False


def list_keys(prefix: str = "") -> List[str]:
    """
    List all cached keys, optionally filtered by *prefix*.
    """
    try:
        client = _get_client()
        pattern = f"{CACHE_KEY_PREFIX}:{prefix}*" if prefix else f"{CACHE_KEY_PREFIX}:*"
        keys: List[str] = []
        cursor = 0
        while True:
            cursor, batch = client.scan(cursor=cursor, match=pattern, count=500)
            keys.extend(batch)
            if cursor == 0:
                break
        return keys
    except (redis.ConnectionError, redis.TimeoutError, redis.RedisError):
        _cache_stats.record_error()
        return []
