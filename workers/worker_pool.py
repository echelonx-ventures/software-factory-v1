"""
Parallel worker pool.

Spawns N worker threads that each poll the Redis distributed queue
independently.  Redis handles concurrency -- no singleton lock needed.

Supports graceful shutdown via signal handlers (SIGINT, SIGTERM).

Usage:
    pool = WorkerPool()
    pool.start()
    # ... later ...
    pool.stop()
"""

import os
import signal
import threading
import time
from typing import Any, Optional

import structlog

logger = structlog.get_logger("worker.pool")

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

WORKER_COUNT = int(os.getenv("WORKER_COUNT", "3"))
POLL_INTERVAL = float(os.getenv("WORKER_POLL_INTERVAL", "2"))
DEQUEUE_TIMEOUT = int(os.getenv("DEQUEUE_TIMEOUT", "5"))
REAP_INTERVAL = 30  # seconds

# ---------------------------------------------------------------------------
# Health tracking
# ---------------------------------------------------------------------------

class WorkerHealth:
    """Thread-level health tracking for the pool."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._health: dict[str, dict] = {}

    def update(self, worker_id: str, **kwargs: Any) -> None:
        with self._lock:
            entry = self._health.setdefault(worker_id, {
                "worker_id": worker_id,
                "status": "idle",
                "started_at": time.time(),
            })
            entry.update(kwargs)
            entry["last_seen"] = time.time()

    def get(self, worker_id: str) -> Optional[dict]:
        with self._lock:
            return dict(self._health.get(worker_id, {}))

    def all(self) -> dict:
        with self._lock:
            return {k: dict(v) for k, v in self._health.items()}

    def count(self) -> int:
        with self._lock:
            running = sum(1 for h in self._health.values() if h.get("status") == "running")
            return running


# ---------------------------------------------------------------------------
# Worker thread
# ---------------------------------------------------------------------------

class WorkerThread(threading.Thread):
    """A single worker thread that polls the distributed queue."""

    def __init__(
        self,
        worker_id: str,
        health: WorkerHealth,
        poll_interval: float = POLL_INTERVAL,
        dequeue_timeout: int = DEQUEUE_TIMEOUT,
    ) -> None:
        super().__init__(daemon=True, name=f"worker-{worker_id}")
        self.worker_id = worker_id
        self.health = health
        self.poll_interval = poll_interval
        self.dequeue_timeout = dequeue_timeout
        self._stop_event = threading.Event()
        self._jobs_processed: int = 0
        self._jobs_failed: int = 0

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        self.health.update(self.worker_id, status="running", thread=threading.current_thread().name)
        logger.info("worker_started", worker_id=self.worker_id)

        while not self._stop_event.is_set():
            job = None
            try:
                from workers.distributed_queue import dequeue, mark_running, unmark_running
                from workers.worker_engine import run_job_with_retry
                from workers.dead_letter import move_to_dlq, MAX_RETRIES

                job = dequeue(timeout=min(self.dequeue_timeout, 2))
                if job is None:
                    time.sleep(self.poll_interval)
                    continue

                job_id = job.get("id", "unknown")
                self.health.update(self.worker_id, status="running", current_job=job_id)

                if job.get("type") == "project_build":
                    from workers.project_builder import run_project_build

                    # Records its own outcome; failed builds are retried by the user
                    outcome = run_project_build(job)
                    self._jobs_processed += outcome == "done"
                    self._jobs_failed += outcome == "failed"
                    continue

                mark_running(job_id, job)

                logger.info("job_dequeued", worker_id=self.worker_id, job_id=job_id)

                # Execute the job with retry
                job_dir = ""  # worker_engine handles output dir creation
                result = run_job_with_retry(job, job_dir)

                # Update job status in queue
                result["worker_id"] = self.worker_id
                if result.get("status") == "done":
                    self._jobs_processed += 1
                    logger.info("job_completed", worker_id=self.worker_id, job_id=job_id)
                elif result.get("status") == "partial":
                    self._jobs_processed += 1
                    logger.warning("job_partial", worker_id=self.worker_id, job_id=job_id)
                else:
                    retries = job.get("retries", 0) + 1
                    job["retries"] = retries
                    if retries >= MAX_RETRIES:
                        error_msg = result.get("error", "unknown error")
                        move_to_dlq(job_id, error_msg, job, retries)
                        self._jobs_failed += 1
                        logger.error(
                            "job_moved_to_dlq",
                            worker_id=self.worker_id,
                            job_id=job_id,
                            retries=retries,
                        )
                    else:
                        # Re-enqueue for retry
                        from workers.distributed_queue import enqueue
                        job["status"] = "queued"
                        enqueue(job)
                        self._jobs_failed += 1
                        logger.info(
                            "job_requeued",
                            worker_id=self.worker_id,
                            job_id=job_id,
                            retries=retries,
                        )

            except Exception as exc:
                self._jobs_failed += 1
                job_id = job.get("id", "unknown") if job else "unknown"
                logger.error(
                    "worker_loop_error",
                    worker_id=self.worker_id,
                    job_id=job_id,
                    error=str(exc),
                )
                self._stop_event.wait(self.poll_interval)  # don't spin on a lasting fault
            finally:
                if job:
                    try:
                        from workers.distributed_queue import unmark_running
                        unmark_running(job.get("id", ""))
                    except Exception:
                        pass

        self.health.update(self.worker_id, status="stopped")
        logger.info(
            "worker_stopped",
            worker_id=self.worker_id,
            jobs_processed=self._jobs_processed,
            jobs_failed=self._jobs_failed,
        )

# ---------------------------------------------------------------------------
# Worker pool
# ---------------------------------------------------------------------------

class WorkerPool:
    """
    Manages a pool of worker threads.

    Usage:
        pool = WorkerPool(count=3)
        pool.start()
        # ... later ...
        pool.stop()
    """

    def __init__(self, count: int = WORKER_COUNT) -> None:
        self.count = count
        self.health = WorkerHealth()
        self._threads: list[WorkerThread] = []
        self._running = False

    def start(self) -> None:
        """Start all worker threads and register signal handlers."""
        if self._running:
            logger.warning("pool_already_running")
            return

        self._running = True
        logger.info("pool_starting", count=self.count)

        for i in range(self.count):
            t = WorkerThread(
                worker_id=f"worker-{i}",
                health=self.health,
            )
            self._threads.append(t)
            t.start()

        threading.Thread(target=self._reap_loop, daemon=True, name="build-reaper").start()

        # Register signal handlers for graceful shutdown
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                signal.signal(sig, self._signal_handler)
            except (OSError, ValueError):
                # signal.signal may fail in non-main threads
                pass

        logger.info("pool_started", count=self.count)

    def stop(self) -> None:
        """Signal all workers to stop and wait for them to finish."""
        if not self._running:
            return

        logger.info("pool_stopping", count=len(self._threads))
        self._running = False

        for t in self._threads:
            t.stop()

        # Wait for threads to finish (up to 30 seconds)
        deadline = time.time() + 30
        for t in self._threads:
            remaining = max(0.1, deadline - time.time())
            t.join(timeout=remaining)

        self._threads.clear()
        logger.info("pool_stopped")

    def _reap_loop(self) -> None:
        """Periodically fail builds whose worker died."""
        from workers.distributed_queue import get_queue_depth, is_redis_available
        from workers.project_builder import fail_interrupted_builds

        while self._running:
            try:
                if is_redis_available():
                    count = fail_interrupted_builds(queue_is_empty=get_queue_depth() == 0)
                    if count:
                        logger.warning("interrupted_builds_failed", count=count)
            except Exception as exc:
                logger.error("build_reaper_error", error=str(exc))
            time.sleep(REAP_INTERVAL)

    def status(self) -> dict:
        """Return pool status summary."""
        threads = self.health.all()
        active = sum(1 for h in threads.values() if h.get("status") == "running")
        return {
            "running": self._running,
            "configured": self.count,
            "active": active,
            "workers": threads,
        }

    def _signal_handler(self, signum: int, frame: Any) -> None:
        """Handle SIGINT / SIGTERM for graceful shutdown."""
        sig_name = signal.Signals(signum).name
        logger.info("signal_received", signal=sig_name)
        self.stop()
