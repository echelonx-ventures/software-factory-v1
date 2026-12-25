"""
Redis-based distributed job queue with connection pooling.

Provides a production-ready queue backed by Redis lists with support for:
- Atomic enqueue/dequeue with blocking pop
- In-progress job tracking
- Queue depth monitoring
- Fallback to in-memory queue when Redis is unavailable

Uses REDIS_URL env var (default: redis://localhost:6379/0).
"""

import json
import os
import time
import uuid
from typing import Any, Optional

import redis

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
REDIS_QUEUE_KEY = os.getenv("REDIS_QUEUE_KEY", "worker:job_queue")
REDIS_DLQ_KEY = os.getenv("REDIS_DLQ_KEY", "worker:dlq")
REDIS_RUNNING_KEY = os.getenv("REDIS_RUNNING_KEY", "worker:running")
REDIS_STATUS_PREFIX = "worker:status:"

MAX_CONNECTIONS = int(os.getenv("REDIS_MAX_CONNECTIONS", "20"))
DEQUEUE_TIMEOUT = int(os.getenv("DEQUEUE_TIMEOUT", "5"))

# ---------------------------------------------------------------------------
# Connection pool (singleton)
# ---------------------------------------------------------------------------

_pool: Optional[redis.ConnectionPool] = None
_client: Optional[redis.Redis] = None
_fallback_mode: bool = False
_fallback_queue: list[dict] = []
_fallback_running: dict[str, dict] = {}


def _get_pool() -> redis.ConnectionPool:
    """Return (or create) a singleton connection pool."""
    global _pool
    if _pool is None:
        _pool = redis.ConnectionPool.from_url(
            REDIS_URL,
            max_connections=MAX_CONNECTIONS,
            decode_responses=True,
            socket_connect_timeout=3,
            socket_timeout=5,
        )
    return _pool


def _get_client() -> redis.Redis:
    """Return (or create) a singleton Redis client using the pool."""
    global _client, _fallback_mode
    if _client is None:
        try:
            pool = _get_pool()
            _client = redis.Redis(connection_pool=pool)
            _client.ping()  # verify connectivity
        except (redis.ConnectionError, redis.TimeoutError):
            _fallback_mode = True
    return _client


def is_redis_available() -> bool:
    """Check if Redis is reachable."""
    global _fallback_mode
    if _fallback_mode:
        return False
    try:
        client = _get_client()
        if _fallback_mode:
            return False
        client.ping()
        return True
    except (redis.ConnectionError, redis.TimeoutError, AttributeError):
        _fallback_mode = True
        return False


# ---------------------------------------------------------------------------
# Core Queue Operations
# ---------------------------------------------------------------------------


def enqueue(job_data: dict) -> str:
    """
    Push a job onto the queue.

    Returns the job_id.  If job_data already contains 'id' it is reused;
    otherwise a new UUID is generated.
    """
    job_id = job_data.get("id", str(uuid.uuid4()))
    job_data["id"] = job_id
    job_data.setdefault("status", "queued")
    job_data.setdefault("queued_at", time.time())
    job_data.setdefault("retries", 0)

    payload = json.dumps(job_data)

    if is_redis_available():
        try:
            client = _get_client()
            client.lpush(REDIS_QUEUE_KEY, payload)
            _set_status(job_id, "queued", job_data)
            return job_id
        except (redis.ConnectionError, redis.TimeoutError):
            _fallback_mode = True

    # Fallback: in-memory list
    _fallback_queue.append(job_data)
    return job_id


def dequeue(timeout: int = DEQUEUE_TIMEOUT) -> Optional[dict]:
    """
    Blocking pop from the queue.  Returns job dict or None on timeout.
    """
    if is_redis_available():
        try:
            client = _get_client()
            result = client.brpop(REDIS_QUEUE_KEY, timeout=timeout)
            if result:
                # result is (key, payload)
                _, payload = result
                job = json.loads(payload)
                job.setdefault("status", "dequeued")
                _set_status(job["id"], "dequeued", job)
                return job
            return None
        except (redis.ConnectionError, redis.TimeoutError, json.JSONDecodeError):
            _fallback_mode = True

    # Fallback: pop from in-memory list
    if _fallback_queue:
        job = _fallback_queue.pop(0)
        return job
    return None


def get_queue_depth() -> int:
    """Return the number of jobs waiting in the queue."""
    if is_redis_available():
        try:
            client = _get_client()
            return client.llen(REDIS_QUEUE_KEY)
        except (redis.ConnectionError, redis.TimeoutError):
            _fallback_mode = True
    return len(_fallback_queue)


# ---------------------------------------------------------------------------
# In-Progress Tracking
# ---------------------------------------------------------------------------


def mark_running(job_id: str, job_data: Optional[dict] = None) -> None:
    """Mark a job as currently being processed by this worker."""
    status_data = {
        "job_id": job_id,
        "status": "running",
        "started_at": time.time(),
        "worker_pid": os.getpid(),
    }
    if job_data:
        status_data.update(job_data)

    if is_redis_available():
        try:
            client = _get_client()
            client.hset(REDIS_RUNNING_KEY, job_id, json.dumps(status_data))
            _set_status(job_id, "running", status_data)
            return
        except (redis.ConnectionError, redis.TimeoutError):
            _fallback_mode = True

    _fallback_running[job_id] = status_data


def unmark_running(job_id: str) -> None:
    """Remove a job from the in-progress set."""
    if is_redis_available():
        try:
            client = _get_client()
            client.hdel(REDIS_RUNNING_KEY, job_id)
            return
        except (redis.ConnectionError, redis.TimeoutError):
            _fallback_mode = True

    _fallback_running.pop(job_id, None)


def get_running_jobs() -> dict:
    """Return all in-progress jobs."""
    if is_redis_available():
        try:
            client = _get_client()
            raw = client.hgetall(REDIS_RUNNING_KEY)
            return {k: json.loads(v) for k, v in raw.items()}
        except (redis.ConnectionError, redis.TimeoutError):
            _fallback_mode = True

    return dict(_fallback_running)


# ---------------------------------------------------------------------------
# Job Status
# ---------------------------------------------------------------------------


def _set_status(job_id: str, status: str, data: Optional[dict] = None) -> None:
    """Store the latest status for a job."""
    status_record = {
        "job_id": job_id,
        "status": status,
        "updated_at": time.time(),
    }
    if data:
        status_record.update(data)

    if is_redis_available():
        try:
            client = _get_client()
            key = f"{REDIS_STATUS_PREFIX}{job_id}"
            client.set(key, json.dumps(status_record), ex=86400)  # 24h TTL
            return
        except (redis.ConnectionError, redis.TimeoutError):
            _fallback_mode = True


def get_status(job_id: str) -> Optional[dict]:
    """Retrieve the status record for a job."""
    if is_redis_available():
        try:
            client = _get_client()
            key = f"{REDIS_STATUS_PREFIX}{job_id}"
            raw = client.get(key)
            if raw:
                return json.loads(raw)
            return None
        except (redis.ConnectionError, redis.TimeoutError, json.JSONDecodeError):
            _fallback_mode = True
    return None


# ---------------------------------------------------------------------------
# Requeue / Retry
# ---------------------------------------------------------------------------


def requeue_failed(job_id: str) -> bool:
    """
    Move a job from the dead-letter queue back to the main queue.
    Returns True if the job was found and requeued.
    """
    if not is_redis_available():
        return False

    try:
        client = _get_client()
        # Scan DLQ for the job
        raw_list = client.lrange(REDIS_DLQ_KEY, 0, -1)
        for raw in raw_list:
            entry = json.loads(raw)
            if entry.get("job_id") == job_id:
                # Remove from DLQ
                client.lrem(REDIS_DLQ_KEY, 1, raw)
                # Rebuild job payload (strip DLQ metadata)
                job_payload = {
                    k: v for k, v in entry.items()
                    if k not in ("dlq_reason", "dlq_at", "error_message")
                }
                job_payload["retries"] = job_payload.get("retries", 0)
                client.lpush(REDIS_QUEUE_KEY, json.dumps(job_payload))
                _set_status(job_id, "requeued")
                return True
        return False
    except (redis.ConnectionError, redis.TimeoutError, json.JSONDecodeError):
        _fallback_mode = True
        return False
