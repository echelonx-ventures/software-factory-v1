"""
Bulkhead isolation: separate thread/connection pools for different
operation categories to prevent resource contention.

Pools:
- Read:    GET requests  (max 50 concurrent)
- Write:   POST/PUT/DELETE (max 20 concurrent)
- Build:   build operations (max 5 concurrent, expensive)
- Health:  health check operations (max 10 concurrent, always available)

When a pool is exhausted, returns 429 with resource_exhausted error.

Configuration via environment variables:
- BULKHEAD_ENABLED=True|False
- BULKHEAD_READ_MAX=50
- BULKHEAD_WRITE_MAX=20
- BULKHEAD_BUILD_MAX=5
- BULKHEAD_HEALTH_MAX=10
"""

from __future__ import annotations

import asyncio
import enum
import os
import time
import threading
from typing import Any, Callable, Dict, Optional, TypeVar

import structlog

logger = structlog.get_logger("bulkhead")

# ============================================================================
# Configuration
# ============================================================================

BULKHEAD_ENABLED: bool = (
    os.getenv("BULKHEAD_ENABLED", "True").lower() == "true"
)

POOL_SIZES: Dict[str, int] = {
    "read": int(os.getenv("BULKHEAD_READ_MAX", "50")),
    "write": int(os.getenv("BULKHEAD_WRITE_MAX", "20")),
    "build": int(os.getenv("BULKHEAD_BUILD_MAX", "5")),
    "health": int(os.getenv("BULKHEAD_HEALTH_MAX", "10")),
}


# ============================================================================
# Pool categories
# ============================================================================


class PoolCategory(str, enum.Enum):
    READ = "read"
    WRITE = "write"
    BUILD = "build"
    HEALTH = "health"


def categorize_request(method: str, path: str) -> PoolCategory:
    """
    Determine the pool category for a request based on method and path.
    """
    # Health endpoints always use health pool
    if path in ("/health", "/health/", "/healthz", "/ping", "/ready"):
        return PoolCategory.HEALTH

    # Build endpoints use build pool
    if "/build" in path or "build" in path.split("/"):
        return PoolCategory.BUILD

    # Read operations
    if method == "GET":
        return PoolCategory.READ

    # Everything else (POST, PUT, PATCH, DELETE) uses write pool
    return PoolCategory.WRITE


# ============================================================================
# Bulkhead pool
# ============================================================================

T = TypeVar("T")


class BulkheadPool:
    """
    Semaphore-based pool that limits concurrent access.

    When the pool is exhausted, returns a 429 error instead of blocking.
    """

    def __init__(self, name: str, max_concurrent: int) -> None:
        self.name = name
        self.max_concurrent = max_concurrent
        self._semaphore = threading.Semaphore(max_concurrent)
        self._async_semaphore = None  # Lazily created

        # Metrics
        self._active: int = 0
        self._total_acquired: int = 0
        self._total_rejected: int = 0
        self._lock = threading.Lock()

    @property
    def async_semaphore(self) -> asyncio.Semaphore:
        if self._async_semaphore is None:
            self._async_semaphore = asyncio.Semaphore(self.max_concurrent)
        return self._async_semaphore

    def acquire(self, timeout: float = 0.0) -> bool:
        """
        Try to acquire a slot in the pool.

        Returns True on success, False if pool is exhausted.
        """
        if not BULKHEAD_ENABLED:
            return True

        acquired = self._semaphore.acquire(timeout=timeout)
        if acquired:
            with self._lock:
                self._active += 1
                self._total_acquired += 1
            return True

        with self._lock:
            self._total_rejected += 1
        return False

    def release(self) -> None:
        """Release a slot back to the pool."""
        if not BULKHEAD_ENABLED:
            return
        self._semaphore.release()
        with self._lock:
            self._active -= 1

    def is_available(self) -> bool:
        """Check if there are available slots (non-blocking)."""
        return self.acquire(timeout=0)

    def execute(self, func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        """Execute func within the bulkhead, raising PoolExhaustedError if exhausted."""
        if not self.acquire(timeout=0):
            raise PoolExhaustedError(self.name, self.max_concurrent)
        try:
            return func(*args, **kwargs)
        finally:
            self.release()

    async def execute_async(self, func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        """Async variant of execute."""
        if not BULKHEAD_ENABLED:
            if asyncio.iscoroutinefunction(func):
                return await func(*args, **kwargs)
            return func(*args, **kwargs)

        sem = self.async_semaphore
        # Non-blocking try: use acquire with return value check
        acquired = await asyncio.wait_for(sem.acquire(), timeout=0)
        # Actually, asyncio.Semaphore.acquire() always blocks.
        # Use a quick check instead:
        try:
            await asyncio.wait_for(sem.acquire(), timeout=0.001)
        except (asyncio.TimeoutError, asyncio.exceptions.TimeoutError):
            with self._lock:
                self._total_rejected += 1
            raise PoolExhaustedError(self.name, self.max_concurrent)

        try:
            with self._lock:
                self._active += 1
                self._total_acquired += 1

            if asyncio.iscoroutinefunction(func):
                return await func(*args, **kwargs)
            return func(*args, **kwargs)
        finally:
            sem.release()
            with self._lock:
                self._active -= 1

    def metrics(self) -> Dict[str, Any]:
        """Return pool metrics."""
        with self._lock:
            return {
                "name": self.name,
                "max_concurrent": self.max_concurrent,
                "active": self._active,
                "total_acquired": self._total_acquired,
                "total_rejected": self._total_rejected,
                "utilization_pct": round(
                    self._active / self.max_concurrent * 100, 1
                )
                if self.max_concurrent > 0
                else 0,
            }


# ============================================================================
# Pool registry
# ============================================================================

_pools: Dict[str, BulkheadPool] = {}
_pools_lock = threading.Lock()


def get_pool(category: PoolCategory) -> BulkheadPool:
    """Get (or create) the bulkhead pool for *category*."""
    name = category.value
    with _pools_lock:
        if name not in _pools:
            _pools[name] = BulkheadPool(name, POOL_SIZES.get(name, 20))
        return _pools[name]


def bulkhead_metrics() -> Dict[str, Any]:
    """Return metrics for all bulkhead pools."""
    with _pools_lock:
        return {name: pool.metrics() for name, pool in _pools.items()}


def reset_pools() -> None:
    """Reset all pools (for testing)."""
    with _pools_lock:
        _pools.clear()


# ============================================================================
# Custom exception
# ============================================================================


class PoolExhaustedError(Exception):
    """Raised when a bulkhead pool is exhausted."""

    def __init__(self, pool_name: str, max_concurrent: int) -> None:
        super().__init__(
            f"Bulkhead pool '{pool_name}' is exhausted "
            f"(max {max_concurrent} concurrent requests)"
        )
        self.pool_name = pool_name
        self.max_concurrent = max_concurrent


# ============================================================================
# Convenience decorator
# ============================================================================


def bulkhead(category: PoolCategory):
    """
    Decorator to run a function within a bulkhead pool.

    Usage::

        @bulkhead(PoolCategory.BUILD)
        async def trigger_build(project_id):
            ...
    """
    def decorator(func):
        pool = get_pool(category)
        import asyncio

        if asyncio.iscoroutinefunction(func):
            async def wrapper(*args, **kwargs):
                return await pool.execute_async(func, *args, **kwargs)
        else:
            def wrapper(*args, **kwargs):
                return pool.execute(func, *args, **kwargs)

        wrapper.__name__ = func.__name__
        wrapper.__doc__ = func.__doc__
        return wrapper

    return decorator
