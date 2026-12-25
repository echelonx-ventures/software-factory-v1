"""
Redis-backed LLM response cache with 24-hour TTL.

Cache key = SHA256(model_name + prompt).  Identical prompts for the same
model return the cached response within the TTL window.

Tracks cache hit/miss metrics for observability.
"""

import hashlib
import json
import os
import time
from typing import Any, Optional, Tuple

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

CACHE_TTL = int(os.getenv("LLM_CACHE_TTL", "86400"))  # 24 hours in seconds

# ---------------------------------------------------------------------------
# Dependencies (lazy import)
# ---------------------------------------------------------------------------

_dq_client = None


def _get_redis():
    """Lazily obtain the Redis client from distributed_queue."""
    global _dq_client
    if _dq_client is None:
        from workers.distributed_queue import _get_client, is_redis_available
        if is_redis_available():
            _dq_client = _get_client()
    return _dq_client


# ---------------------------------------------------------------------------
# Cache key computation
# ---------------------------------------------------------------------------

def _cache_key(model: str, prompt: str) -> str:
    """SHA256 of concatenated model + prompt."""
    raw = f"{model}:{prompt}"
    return f"llm:cache:{hashlib.sha256(raw.encode('utf-8')).hexdigest()}"


# ---------------------------------------------------------------------------
# Core operations
# ---------------------------------------------------------------------------

_cache_hits: int = 0
_cache_misses: int = 0


def cache_get(model: str, prompt: str) -> Optional[str]:
    """
    Retrieve a cached LLM response.
    Returns the cached response string, or None on miss.
    """
    global _cache_hits, _cache_misses

    client = _get_redis()
    if client is None:
        _cache_misses += 1
        return None

    try:
        key = _cache_key(model, prompt)
        raw = client.get(key)
        if raw is not None:
            _cache_hits += 1
            return raw  # already a string (decode_responses=True)
        _cache_misses += 1
        return None
    except Exception:
        _cache_misses += 1
        return None


def cache_set(model: str, prompt: str, response: str) -> None:
    """Store an LLM response in the cache with TTL."""
    client = _get_redis()
    if client is None:
        return

    try:
        key = _cache_key(model, prompt)
        client.set(key, response, ex=CACHE_TTL)
    except Exception:
        pass  # non-fatal — cache write failure should not block execution


def cache_stats() -> dict:
    """Return hit / miss / rate metrics."""
    global _cache_hits, _cache_misses
    total = _cache_hits + _cache_misses
    rate = (_cache_hits / total * 100) if total > 0 else 0.0
    return {
        "hits": _cache_hits,
        "misses": _cache_misses,
        "total": total,
        "hit_rate_pct": round(rate, 2),
    }


def reset_stats() -> None:
    """Reset hit/miss counters (useful for testing)."""
    global _cache_hits, _cache_misses
    _cache_hits = 0
    _cache_misses = 0
