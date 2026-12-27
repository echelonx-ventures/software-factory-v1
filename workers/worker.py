"""
Distributed worker entry point.

Replaces the old singleton file-queue worker with a multi-threaded pool
that polls a Redis distributed queue.  Falls back to in-memory queue when
Redis is unavailable.

Features:
- WorkerPool with configurable thread count (WORKER_COUNT, default 3)
- Structured logging
- Graceful shutdown via SIGINT / SIGTERM signal handlers
- Prometheus metrics endpoint (:9091)
- Health check HTTP server (:9001)

Environment variables:
    WORKER_COUNT       Number of worker threads (default: 3)
    OLLAMA_URL         Ollama server for project builds (default: http://localhost:11434)
    BUILD_MODEL        Model for project builds (default: the first one installed)
    OUTPUTS_DIR        Where build files are stored; must be shared with the API
    REDIS_URL          Redis connection string (default: redis://localhost:6379/0)
    DATABASE_URL       PostgreSQL connection string
    MODEL_TIMEOUT      Seconds per model subprocess call (default: 240)
    MAX_PROMPT_CHARS   Max prompt length (default: 5000)
    MAX_RETRIES        Max retry attempts before DLQ (default: 3)
    ALLOWED_MODELS     Comma-separated model whitelist
    LOG_LEVEL          Logging level (default: INFO)
    LOG_FORMAT         json or pretty (default: json)
"""

import json
import logging
import os
import signal
import sys
import threading
import time
from http.server import HTTPServer, BaseHTTPRequestHandler
from typing import Any

import structlog

structlog.configure(
    processors=[
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.format_exc_info,
        structlog.dev.ConsoleRenderer()
        if os.getenv("LOG_FORMAT", "json") == "pretty"
        else structlog.processors.JSONRenderer(),
    ],
    wrapper_class=structlog.make_filtering_bound_logger(
        logging.getLevelName(os.getenv("LOG_LEVEL", "INFO").upper())
    ),
)

logger = structlog.get_logger("worker.main")

# ---------------------------------------------------------------------------
# Health check server (runs in a background thread)
# ---------------------------------------------------------------------------

HEALTH_PORT = int(os.getenv("WORKER_HEALTH_PORT", "9001"))
METRICS_PORT = int(os.getenv("WORKER_METRICS_PORT", "9091"))

_pool_instance = None


class HealthHandler(BaseHTTPRequestHandler):
    """Simple health check HTTP handler."""

    def do_GET(self) -> None:  # type: ignore[override]
        if self.path == "/health":
            status = _pool_instance.status() if _pool_instance else {}
            body = json.dumps({
                "status": "healthy" if status.get("running") else "starting",
                "active_workers": status.get("active", 0),
                "configured_workers": status.get("configured", 0),
                "workers": status.get("workers", {}),
            }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/metrics":
            # Prometheus-format metrics
            lines = [
                "# HELP worker_pool_configured Number of configured workers",
                "# TYPE worker_pool_configured gauge",
                f'worker_pool_configured {(_pool_instance.count if _pool_instance else 0)}',
                "# HELP worker_pool_active Number of currently active workers",
                "# TYPE worker_pool_active gauge",
                f'worker_pool_active {(_pool_instance.health.count() if _pool_instance else 0)}',
            ]
            # Cache metrics
            try:
                from workers.model_cache import cache_stats
                stats = cache_stats()
                lines.extend([
                    "# HELP llm_cache_hits Total cache hits",
                    "# TYPE llm_cache_hits counter",
                    f'llm_cache_hits {stats["hits"]}',
                    "# HELP llm_cache_misses Total cache misses",
                    "# TYPE llm_cache_misses counter",
                    f'llm_cache_misses {stats["misses"]}',
                    "# HELP llm_cache_hit_rate Cache hit rate percentage",
                    "# TYPE llm_cache_hit_rate gauge",
                    f'llm_cache_hit_rate {stats["hit_rate_pct"]}',
                ])
            except Exception:
                pass

            # DLQ depth
            try:
                from workers.dead_letter import dlq_depth
                lines.extend([
                    "# HELP worker_dlq_depth Number of jobs in dead-letter queue",
                    "# TYPE worker_dlq_depth gauge",
                    f'worker_dlq_depth {dlq_depth()}',
                ])
            except Exception:
                pass

            # Queue depth
            try:
                from workers.distributed_queue import get_queue_depth
                lines.extend([
                    "# HELP worker_queue_depth Number of jobs waiting in queue",
                    "# TYPE worker_queue_depth gauge",
                    f'worker_queue_depth {get_queue_depth()}',
                ])
            except Exception:
                pass

            lines.append("")
            body = "\n".join(lines).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format: str, *args: Any) -> None:
        """Suppress default access logging."""
        pass


def _run_health_server(port: int) -> None:
    """Run the health check / metrics HTTP server."""
    server = HTTPServer(("0.0.0.0", port), HealthHandler)
    server.serve_forever()


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    global _pool_instance

    worker_count = int(os.getenv("WORKER_COUNT", "3"))

    logger.info(
        "worker_starting",
        worker_count=worker_count,
        pid=os.getpid(),
    )

    # Start health check server in background
    health_thread = threading.Thread(
        target=_run_health_server,
        args=(HEALTH_PORT,),
        daemon=True,
        name="health-server",
    )
    health_thread.start()
    logger.info("health_server_started", port=HEALTH_PORT)

    # Start metrics server in background
    metrics_thread = threading.Thread(
        target=_run_health_server,
        args=(METRICS_PORT,),
        daemon=True,
        name="metrics-server",
    )
    metrics_thread.start()
    logger.info("metrics_server_started", port=METRICS_PORT)

    # Create and start the worker pool
    from workers.worker_pool import WorkerPool

    _pool_instance = WorkerPool(count=worker_count)
    _pool_instance.start()

    logger.info("worker_ready", pid=os.getpid(), workers=worker_count)

    # Block the main thread (pool runs in daemon threads)
    try:
        while _pool_instance.status()["running"]:
            time.sleep(1)
    except KeyboardInterrupt:
        logger.info("keyboard_interrupt")
    finally:
        _pool_instance.stop()
        logger.info("worker_shutdown_complete")


if __name__ == "__main__":
    main()
