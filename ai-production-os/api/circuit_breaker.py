"""
Circuit breaker pattern for downstream service protection.

Provides per-service circuit breakers for Ollama, PostgreSQL, Redis,
and worker pools.

States:
- CLOSED:  normal operation, requests pass through
- OPEN:    service is failing, requests are rejected immediately
- HALF_OPEN: testing recovery, one probe request is allowed

Configuration via environment variables:
- CIRCUIT_BREAKER_ENABLED=True|False
- CIRCUIT_BREAKER_FAILURE_THRESHOLD=5
- CIRCUIT_BREAKER_FAILURE_WINDOW_S=60
- CIRCUIT_BREAKER_RECOVERY_TIMEOUT_S=30

Each service gets an independent circuit breaker so that an Ollama
outage does not affect database access.
"""

from __future__ import annotations

import enum
import os
import time
import threading
from typing import Any, Callable, Dict, Optional, TypeVar

import structlog

# ============================================================================
# Configuration
# ============================================================================

CIRCUIT_BREAKER_ENABLED: bool = (
    os.getenv("CIRCUIT_BREAKER_ENABLED", "True").lower() == "true"
)

FAILURE_THRESHOLD: int = int(os.getenv("CIRCUIT_BREAKER_FAILURE_THRESHOLD", "5"))
FAILURE_WINDOW_S: int = int(os.getenv("CIRCUIT_BREAKER_FAILURE_WINDOW_S", "60"))
RECOVERY_TIMEOUT_S: int = int(os.getenv("CIRCUIT_BREAKER_RECOVERY_TIMEOUT_S", "30"))

logger = structlog.get_logger("circuit_breaker")

# ============================================================================
# State enum
# ============================================================================


class CircuitState(str, enum.Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


# ============================================================================
# Per-service circuit breaker
# ============================================================================

T = TypeVar("T")


class CircuitBreaker:
    """
    Thread-safe circuit breaker for a single downstream service.

    - 5 failures within 60s  -> OPEN
    - Wait 30s                -> HALF_OPEN (probe one request)
    - Probe succeeds          -> CLOSED
    - Probe fails             -> OPEN (reset 30s timer)
    """

    def __init__(
        self,
        service: str,
        failure_threshold: int = FAILURE_THRESHOLD,
        failure_window_s: int = FAILURE_WINDOW_S,
        recovery_timeout_s: int = RECOVERY_TIMEOUT_S,
    ) -> None:
        self.service = service
        self.failure_threshold = failure_threshold
        self.failure_window_s = failure_window_s
        self.recovery_timeout_s = recovery_timeout_s

        self._state: CircuitState = CircuitState.CLOSED
        self._failures: list[float] = []  # timestamps of recent failures
        self._opened_at: Optional[float] = None
        self._lock = threading.Lock()

        # Metrics
        self._total_openings: int = 0
        self._total_closings: int = 0
        self._total_rejections: int = 0

    @property
    def state(self) -> CircuitState:
        with self._lock:
            self._check_state_transition()
            return self._state

    def _check_state_transition(self) -> None:
        """Transition from OPEN -> HALF_OPEN when recovery timeout elapsed."""
        if self._state == CircuitState.OPEN and self._opened_at is not None:
            elapsed = time.time() - self._opened_at
            if elapsed >= self.recovery_timeout_s:
                self._state = CircuitState.HALF_OPEN
                logger.info(
                    "circuit_half_open",
                    service=self.service,
                    elapsed_s=round(elapsed, 1),
                )

    def _prune_failures(self) -> None:
        """Remove failure timestamps older than the failure window."""
        cutoff = time.time() - self.failure_window_s
        self._failures = [t for t in self._failures if t > cutoff]

    def record_success(self) -> None:
        with self._lock:
            previous = self._state
            self._failures.clear()
            self._state = CircuitState.CLOSED
            self._opened_at = None
            if previous != CircuitState.CLOSED:
                self._total_closings += 1
                logger.info(
                    "circuit_closed",
                    service=self.service,
                    previous_state=previous.value,
                )

    def record_failure(self) -> None:
        with self._lock:
            now = time.time()
            self._failures.append(now)
            self._prune_failures()

            if len(self._failures) >= self.failure_threshold:
                self._state = CircuitState.OPEN
                self._opened_at = now
                self._total_openings += 1
                logger.warning(
                    "circuit_opened",
                    service=self.service,
                    failure_count=len(self._failures),
                    window_s=self.failure_window_s,
                )

    def is_available(self) -> bool:
        """Check if requests are allowed through."""
        with self._lock:
            self._check_state_transition()
            if self._state == CircuitState.CLOSED:
                return True
            if self._state == CircuitState.HALF_OPEN:
                return True  # Allow one probe
            # OPEN
            self._total_rejections += 1
            return False

    def execute(
        self,
        func: Callable[..., T],
        fallback: Optional[Callable[[], T]] = None,
        *args: Any,
        **kwargs: Any,
    ) -> T:
        """
        Execute *func* through the circuit breaker.

        If the circuit is OPEN and no fallback is provided, raises
        CircuitOpenError.  If a fallback is provided, it is called instead.
        """
        if not CIRCUIT_BREAKER_ENABLED:
            return func(*args, **kwargs)

        if not self.is_available():
            if fallback is not None:
                return fallback()
            raise CircuitOpenError(self.service)

        try:
            result = func(*args, **kwargs)
            self.record_success()
            return result
        except Exception as exc:
            self.record_failure()
            raise

    async def execute_async(
        self,
        func: Callable[..., T],
        fallback: Optional[Callable[[], T]] = None,
        *args: Any,
        **kwargs: Any,
    ) -> T:
        """Async variant of execute."""
        import asyncio

        if not CIRCUIT_BREAKER_ENABLED:
            return await func(*args, **kwargs)

        if not self.is_available():
            if fallback is not None:
                return fallback()
            raise CircuitOpenError(self.service)

        try:
            if asyncio.iscoroutinefunction(func):
                result = await func(*args, **kwargs)
            else:
                result = func(*args, **kwargs)
            self.record_success()
            return result
        except Exception as exc:
            self.record_failure()
            raise

    def metrics(self) -> Dict[str, Any]:
        """Return current circuit breaker metrics."""
        with self._lock:
            return {
                "service": self.service,
                "state": self._state.value,
                "failure_count": len(self._failures),
                "total_openings": self._total_openings,
                "total_closings": self._total_closings,
                "total_rejections": self._total_rejections,
            }


# ============================================================================
# Circuit breaker registry (per-service singletons)
# ============================================================================

_registry: Dict[str, CircuitBreaker] = {}
_registry_lock = threading.Lock()


def get_circuit_breaker(service: str) -> CircuitBreaker:
    """
    Get (or create) the circuit breaker for *service*.

    Known service names: 'ollama', 'postgres', 'redis', 'workers'.
    """
    with _registry_lock:
        if service not in _registry:
            _registry[service] = CircuitBreaker(service)
        return _registry[service]


def circuit_breaker_metrics() -> Dict[str, Any]:
    """Return metrics for all registered circuit breakers."""
    with _registry_lock:
        return {name: cb.metrics() for name, cb in _registry.items()}


# ============================================================================
# Custom exception
# ============================================================================


class CircuitOpenError(Exception):
    """Raised when the circuit breaker is OPEN and rejecting requests."""

    def __init__(self, service: str) -> None:
        super().__init__(
            f"Circuit breaker OPEN for service '{service}'. "
            f"Service is temporarily unavailable."
        )
        self.service = service


# ============================================================================
# Convenience decorators
# ============================================================================


def circuit_broken(service: str):
    """
    Decorator for async functions that should be protected by a circuit breaker.

    Usage::

        @circuit_broken("ollama")
        async def call_ollama(prompt):
            ...
    """
    def decorator(func):
        cb = get_circuit_breaker(service)

        import asyncio
        if asyncio.iscoroutinefunction(func):
            async def wrapper(*args, **kwargs):
                return await cb.execute_async(func, None, *args, **kwargs)
        else:
            def wrapper(*args, **kwargs):
                return cb.execute(func, None, *args, **kwargs)

        wrapper.__name__ = func.__name__
        wrapper.__doc__ = func.__doc__
        return wrapper

    return decorator
