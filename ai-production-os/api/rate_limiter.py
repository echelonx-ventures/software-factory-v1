"""
Tier-based distributed rate limiting with Redis-backed token bucket algorithm.

Configuration via environment variables:
- RATE_LIMIT_ENABLED=True|False
- RATE_LIMIT_REDIS_HOST / RATE_LIMIT_REDIS_PORT / RATE_LIMIT_REDIS_PASSWORD
- RATE_LIMIT_REDIS_DB=2

Per-tier limits (default):
- Starter:  20 req/min,  5 build/min,  100K tokens/day
- Growth:   100 req/min, 20 build/min,  500K tokens/day
- Pro:      500 req/min, 100 build/min, 2M tokens/day
- Enterprise: unlimited

Endpoints:
- RATE_LIMITED: all endpoints
- BUILD_LIMITED: /projects, /projects/{id}/build

Burst: 2x normal limit for 30s windows.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import time
from enum import Enum
from typing import Any, Dict, Optional, Tuple

import redis

# ============================================================================
# Configuration
# ============================================================================

RATE_LIMIT_ENABLED: bool = os.getenv("RATE_LIMIT_ENABLED", "True").lower() == "true"

REDIS_HOST: str = os.getenv("RATE_LIMIT_REDIS_HOST", os.getenv("REDIS_HOST", "redis"))
REDIS_PORT: int = int(os.getenv("RATE_LIMIT_REDIS_PORT", os.getenv("REDIS_PORT", "6379")))
REDIS_PASSWORD: Optional[str] = os.getenv("RATE_LIMIT_REDIS_PASSWORD")
REDIS_DB: int = int(os.getenv("RATE_LIMIT_REDIS_DB", "2"))

KEY_PREFIX: str = "rl"

# ============================================================================
# Tier definitions
# ============================================================================


class Tier(str, Enum):
    STARTER = "starter"
    GROWTH = "growth"
    PRO = "pro"
    ENTERPRISE = "enterprise"


_TIER_LIMITS: Dict[Tier, Dict[str, Any]] = {
    Tier.STARTER: {
        "req_per_min": 120,
        "build_per_min": 5,
        "tokens_per_day": 100_000,
        "burst_multiplier": 2.0,
        "burst_window_s": 30,
    },
    Tier.GROWTH: {
        "req_per_min": 300,
        "build_per_min": 20,
        "tokens_per_day": 500_000,
        "burst_multiplier": 2.0,
        "burst_window_s": 30,
    },
    Tier.PRO: {
        "req_per_min": 500,
        "build_per_min": 100,
        "tokens_per_day": 2_000_000,
        "burst_multiplier": 2.0,
        "burst_window_s": 30,
    },
    Tier.ENTERPRISE: {
        "req_per_min": -1,  # unlimited
        "build_per_min": -1,
        "tokens_per_day": -1,
        "burst_multiplier": 1.0,
        "burst_window_s": 30,
    },
}

# Per-endpoint overrides (stricter than tier defaults)
_ENDPOINT_LIMITS: Dict[str, Dict[str, int]] = {
    "/projects": {"build_per_min": 3},  # project creation
    "/projects/{project_id}/build": {"build_per_min": 2},  # build trigger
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
            max_connections=30,
            socket_connect_timeout=2,
            socket_timeout=2,
            retry_on_timeout=True,
            health_check_interval=30,
        )
    return _pool


def _client() -> redis.Redis:
    return redis.Redis(connection_pool=_get_pool())


# ============================================================================
# Token bucket (Lua script for atomicity)
# ============================================================================

# Lua script for token bucket: atomically check & consume tokens.
# KEYS[1] = bucket key
# ARGV[1] = now (float as string)
# ARGV[2] = window size in seconds
# ARGV[3] = max tokens
# ARGV[4] = tokens to consume
# Returns: [allowed (0/1), remaining, reset_at, current_count]
_TOKEN_BUCKET_LUA = """
local key       = KEYS[1]
local now       = tonumber(ARGV[1])
local window    = tonumber(ARGV[2])
local max_tk    = tonumber(ARGV[3])
local consume   = tonumber(ARGV[4])

-- Unbounded = unlimited
if max_tk < 0 then
    return {1, max_tk, now + window, 0}
end

local reset_at  = math.floor(now / window) * window + window
local bucket    = key .. ":" .. tostring(reset_at)

local count = tonumber(redis.call('GET', bucket) or "0")
if count == nil then count = 0 end

local remaining = max_tk - count

if remaining >= consume then
    redis.call('INCRBY', bucket, consume)
    redis.call('EXPIRE', bucket, math.ceil(window * 2))
    return {1, remaining - consume, reset_at, count + consume}
else
    redis.call('EXPIRE', bucket, math.ceil(window * 2))
    return {0, remaining, reset_at, count}
end
"""

_TOKEN_BUCKET_SHA: Optional[str] = None


def _ensure_sha(client: redis.Redis) -> str:
    global _TOKEN_BUCKET_SHA
    if _TOKEN_BUCKET_SHA is None:
        _TOKEN_BUCKET_SHA = client.script_load(_TOKEN_BUCKET_LUA)
    return _TOKEN_BUCKET_SHA


# ============================================================================
# Public API
# ============================================================================


def get_tier_limits(tier: Tier) -> Dict[str, Any]:
    """Return the limit configuration for a given tier."""
    return _TIER_LIMITS[tier]


def resolve_tier(org_id: str) -> Tier:
    """
    Resolve a tier from org_id.  In production this would query the DB.
    For now, default to STARTER unless the org_id contains 'enterprise'.
    """
    if "enterprise" in org_id.lower():
        return Tier.ENTERPRISE
    return Tier.STARTER


def check_rate_limit(
    org_id: str,
    endpoint: str = "",
    tier: Optional[Tier] = None,
    method: str = "GET",
) -> Tuple[bool, Dict[str, Any]]:
    """
    Check whether the request is within rate limits.

    Returns (allowed, headers_dict).

    *headers_dict* contains X-RateLimit-Limit, X-RateLimit-Remaining,
    X-RateLimit-Reset, and (on 429) Retry-After.
    """
    if not RATE_LIMIT_ENABLED:
        return True, {}

    if tier is None:
        tier = resolve_tier(org_id)

    limits = _TIER_LIMITS[tier]

    # Determine which limit applies based on endpoint
    # Only creating or building a project is expensive; reads (such as status
    # polling) use the general limit.
    is_build_endpoint = method == "POST" and endpoint.rstrip("/").endswith(
        ("/projects", "/build")
    )
    if is_build_endpoint:
        limit_key = "build_per_min"
    else:
        limit_key = "req_per_min"

    max_tokens = limits[limit_key]
    window = 60  # seconds

    # Apply endpoint-specific overrides
    for ep_pattern, ep_limits in _ENDPOINT_LIMITS.items():
        if ep_pattern in endpoint:
            if limit_key in ep_limits:
                max_tokens = ep_limits[limit_key]
            break

    # Burst: temporarily increase limit for burst_window
    now = time.time()
    effective_limit = max_tokens
    if max_tokens > 0:
        burst_mult = limits.get("burst_multiplier", 1.0)
        burst_window = limits.get("burst_window_s", 0)
        if burst_window > 0:
            # Allow burst tokens in addition to base
            effective_limit = int(max_tokens * burst_mult)

    # Redis key
    bucket_key = f"{KEY_PREFIX}:{tier.value}:{org_id}:{limit_key}"

    try:
        client = _client()
        sha = _ensure_sha(client)
        result = client.evalsha(
            sha, 1,
            bucket_key,
            str(now),
            str(window),
            str(effective_limit),
            "1",  # consume 1 token
        )

        allowed = int(result[0]) == 1
        remaining = int(result[1])
        reset_at = int(result[2])
        current_count = int(result[3])

        headers: Dict[str, str] = {
            "X-RateLimit-Limit": str(effective_limit),
            "X-RateLimit-Remaining": str(max(remaining, 0)),
            "X-RateLimit-Reset": str(reset_at),
        }

        if not allowed:
            retry_after = max(1, reset_at - int(now))
            headers["Retry-After"] = str(retry_after)

        return allowed, headers

    except (redis.ConnectionError, redis.TimeoutError, redis.RedisError):
        # Graceful degradation: allow request if Redis is down
        return True, {}


async def check_rate_limit_async(
    org_id: str,
    endpoint: str = "",
    tier: Optional[Tier] = None,
) -> Tuple[bool, Dict[str, Any]]:
    """Async wrapper around check_rate_limit (runs in executor)."""
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(
        None, lambda: check_rate_limit(org_id, endpoint, tier)
    )


def record_token_usage(
    org_id: str, tokens: int, tier: Optional[Tier] = None
) -> bool:
    """
    Record daily token usage for a org.  Returns True if within limit.
    """
    if not RATE_LIMIT_ENABLED:
        return True

    if tier is None:
        tier = resolve_tier(org_id)

    limits = _TIER_LIMITS[tier]
    daily_limit = limits["tokens_per_day"]
    if daily_limit < 0:
        return True

    today = time.strftime("%Y-%m-%d")
    bucket_key = f"{KEY_PREFIX}:{tier.value}:{org_id}:tokens:{today}"

    try:
        client = _client()
        current = int(client.get(bucket_key) or "0")
        if current + tokens > daily_limit:
            return False
        client.incrby(bucket_key, tokens)
        client.expire(bucket_key, 86400 * 2)
        return True
    except (redis.ConnectionError, redis.TimeoutError, redis.RedisError):
        return True
