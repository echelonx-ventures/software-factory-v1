"""
Health check utilities for real dependency verification.

Provides health checks for PostgreSQL, Redis, Ollama, and disk space.
"""

import os
import time
import shutil
import json
from typing import Dict, Any, Optional

import structlog

logger = structlog.get_logger("health")


VERSION = os.getenv("APP_VERSION", "1.0.0")
_START_TIME = time.time()


def _check_postgres(
    db_config: Optional[Dict[str, str]] = None,
    db_connection_func=None,
) -> Dict[str, Any]:
    """
    Check PostgreSQL connectivity by executing SELECT 1.

    Args:
        db_config: dict with host, dbname, user, password keys
                   OR db_connection_func: callable returning a psycopg2 connection
    """
    start = time.perf_counter()
    try:
        if db_connection_func:
            conn = db_connection_func()
        else:
            import psycopg2
            config = db_config or {
                "host": os.getenv("DB_HOST", "postgres"),
                "port": os.getenv("DB_PORT", "5432"),
                "dbname": os.getenv("DB_NAME", "ai_os"),
                "user": os.getenv("DB_USER", "postgres"),
                "password": os.getenv("DB_PASSWORD", "postgres"),
            }
            conn = psycopg2.connect(**config)

        cur = conn.cursor()
        cur.execute("SELECT 1")
        cur.close()
        conn.close()

        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        return {"status": "ok", "latency_ms": latency_ms}
    except Exception as e:
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        logger.error("health_check_failed", check="database", error=str(e))
        return {"status": "error", "latency_ms": latency_ms, "detail": "Database connection failed"}


def _check_redis(
    redis_client=None,
) -> Dict[str, Any]:
    """
    Check Redis connectivity by executing PING.

    Args:
        redis_client: optional pre-configured redis.Redis instance
    """
    start = time.perf_counter()
    try:
        if redis_client is None:
            import redis
            redis_client = redis.Redis(
                host=os.getenv("REDIS_HOST", "redis"),
                port=int(os.getenv("REDIS_PORT", "6379")),
                password=os.getenv("REDIS_PASSWORD") or None,
                socket_connect_timeout=3,
                decode_responses=True,
            )
        result = redis_client.ping()
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        if result:
            return {"status": "ok", "latency_ms": latency_ms}
        return {"status": "error", "latency_ms": latency_ms, "detail": "PING returned False"}
    except Exception as e:
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        logger.error("health_check_failed", check="redis", error=str(e))
        return {"status": "error", "latency_ms": latency_ms, "detail": "Redis connection failed"}


def _check_ollama(
    base_url: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Check Ollama availability by listing loaded models.

    Args:
        base_url: Ollama API base URL (default: http://localhost:11434)
    """
    start = time.perf_counter()
    url = base_url or os.getenv("OLLAMA_URL", "http://localhost:11434")
    try:
        import urllib.request
        req = urllib.request.Request(f"{url}/api/tags")
        resp = urllib.request.urlopen(req, timeout=5)
        data = json.loads(resp.read())
        models = [m.get("name") for m in data.get("models", [])]
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        return {
            "status": "ok",
            "latency_ms": latency_ms,
            "models_available": models,
        }
    except Exception as e:
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        logger.error("health_check_failed", check="ollama", error=str(e))
        return {
            "status": "error",
            "latency_ms": latency_ms,
            "detail": "Ollama not available",
        }


def _check_disk(
    path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Check disk space for the outputs directory.

    Args:
        path: directory to check (default: ./outputs)
    """
    check_path = path or os.getenv("OUTPUTS_DIR", "outputs")
    try:
        usage = shutil.disk_usage(check_path)
        percent = round((usage.used / usage.total) * 100, 1)
        status = "ok"
        if percent > 90:
            status = "critical"
        elif percent > 75:
            status = "warning"
        return {"status": status, "usage_percent": percent}
    except Exception as e:
        logger.error("health_check_failed", check="disk", error=str(e))
        return {"status": "error", "detail": f"Could not check disk at {check_path}"}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def get_health_response(
    postgres_config: Optional[Dict[str, str]] = None,
    redis_client=None,
    db_connection_func=None,
    ollama_url: Optional[str] = None,
    disk_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Run all health checks and return a structured response.

    Returns:
        {
            "status": "healthy" | "degraded" | "unhealthy",
            "checks": { ... },
            "uptime_seconds": float,
            "version": str,
        }
    """
    checks = {}

    # PostgreSQL
    checks["database"] = _check_postgres(
        db_config=postgres_config,
        db_connection_func=db_connection_func,
    )

    # Redis
    checks["redis"] = _check_redis(redis_client=redis_client)

    # Ollama
    checks["ollama"] = _check_ollama(base_url=ollama_url)

    # Disk
    checks["disk"] = _check_disk(path=disk_path)

    # Determine overall status
    statuses = [c.get("status") for c in checks.values()]
    if all(s == "ok" for s in statuses):
        overall = "healthy"
    elif any(checks[k]["status"] == "error" for k in ("database", "redis")):
        overall = "unhealthy"
    else:
        overall = "degraded"

    uptime = round(time.time() - _START_TIME, 1)

    return {
        "status": overall,
        "checks": checks,
        "uptime_seconds": uptime,
        "version": VERSION,
    }
