"""
Dead Letter Queue (DLQ) for failed jobs.

Failed jobs are moved to a Redis list after exhausting retries.  DLQ entries
include the error message and a timestamp.  Operators can list, retry, or
purge DLQ entries.

Also sends alerts (via logging / webhook placeholder) when a job hits the DLQ.
"""

import json
import os
import time
from typing import Any, Optional

import structlog

logger = structlog.get_logger("worker.dead_letter")

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

REDIS_DLQ_KEY = os.getenv("REDIS_DLQ_KEY", "worker:dlq")
MAX_RETRIES = int(os.getenv("MAX_RETRIES", "3"))
DLQ_ALERT_WEBHOOK = os.getenv("DLQ_ALERT_WEBHOOK", "")

# ---------------------------------------------------------------------------
# Lazy Redis access
# ---------------------------------------------------------------------------

_redis_client = None


def _get_redis():
    """Lazily obtain the Redis client."""
    global _redis_client
    if _redis_client is None:
        try:
            from workers.distributed_queue import _get_client, is_redis_available
            if is_redis_available():
                _redis_client = _get_client()
        except Exception:
            pass
    return _redis_client


# ---------------------------------------------------------------------------
# Alerting (simple logging + optional webhook)
# ---------------------------------------------------------------------------

def _send_alert(job_id: str, error_message: str, retry_count: int) -> None:
    """Log an alert and optionally POST to a webhook."""
    logger.error(
        "job_moved_to_dlq",
        job_id=job_id,
        error=error_message,
        retry_count=retry_count,
    )

    if DLQ_ALERT_WEBHOOK:
        try:
            import urllib.request
            payload = json.dumps({
                "job_id": job_id,
                "error": error_message,
                "retry_count": retry_count,
                "timestamp": time.time(),
            }).encode()
            req = urllib.request.Request(
                DLQ_ALERT_WEBHOOK,
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5):
                pass
        except Exception:
            logger.warning("dlq_alert_webhook_failed", url=DLQ_ALERT_WEBHOOK)


# ---------------------------------------------------------------------------
# Core operations
# ---------------------------------------------------------------------------


def move_to_dlq(job_id: str, error_message: str, job_data: Optional[dict] = None, retry_count: int = MAX_RETRIES) -> None:
    """
    Move a failed job into the DLQ.
    """
    entry = {
        "job_id": job_id,
        "error_message": error_message,
        "retry_count": retry_count,
        "max_retries": MAX_RETRIES,
        "dlq_at": time.time(),
        "dlq_reason": error_message,
    }
    if job_data:
        entry["original_job"] = job_data

    client = _get_redis()
    if client is not None:
        try:
            client.lpush(REDIS_DLQ_KEY, json.dumps(entry))
        except Exception:
            pass  # best-effort

    _send_alert(job_id, error_message, retry_count)


def list_dlq(limit: int = 100) -> list[dict]:
    """Return up to *limit* entries from the DLQ (newest first)."""
    client = _get_redis()
    if client is None:
        return []

    try:
        raw = client.lrange(REDIS_DLQ_KEY, 0, limit - 1)
        return [json.loads(r) for r in raw]
    except Exception:
        return []


def dlq_depth() -> int:
    """Return the number of entries in the DLQ."""
    client = _get_redis()
    if client is None:
        return 0
    try:
        return client.llen(REDIS_DLQ_KEY)
    except Exception:
        return 0


def retry_job(job_id: str) -> bool:
    """
    Pull a job from the DLQ and re-enqueue it via distributed_queue.
    Returns True if found and requeued.
    """
    from workers.distributed_queue import requeue_failed
    return requeue_failed(job_id)


def purge_dlq() -> int:
    """Remove all entries from the DLQ.  Returns count of removed items."""
    client = _get_redis()
    if client is None:
        return 0

    try:
        count = client.llen(REDIS_DLQ_KEY)
        client.delete(REDIS_DLQ_KEY)
        logger.info("dlq_purged", count=count)
        return count
    except Exception:
        return 0
