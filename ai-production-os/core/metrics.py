"""
Prometheus metrics collection for FastAPI services.

Exports:
- PrometheusMiddleware  (auto-collects HTTP request metrics)
- metrics_registry  (for custom collectors)
- Individual metric counters/gauges/histograms
"""

import os
import time
from typing import Callable

from starlette.types import ASGIApp, Scope, Receive, Send
from starlette.requests import Request

from prometheus_client import (
    Counter,
    Gauge,
    Histogram,
    generate_latest,
    CONTENT_TYPE_LATEST,
    REGISTRY,
)
from prometheus_client import CollectorRegistry

# ---------------------------------------------------------------------------
# Metrics definitions
# ---------------------------------------------------------------------------

METRICS_NAMESPACE = os.getenv("METRICS_NAMESPACE", "ai_os")

http_requests_total = Counter(
    f"{METRICS_NAMESPACE}_http_requests_total",
    "Total HTTP requests",
    ["method", "endpoint", "status_code"],
)

http_request_duration_seconds = Histogram(
    f"{METRICS_NAMESPACE}_http_request_duration_seconds",
    "HTTP request duration in seconds",
    ["method", "endpoint"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0),
)

build_jobs_total = Counter(
    f"{METRICS_NAMESPACE}_build_jobs_total",
    "Total build jobs",
    ["status", "module"],
)

model_inference_duration_seconds = Histogram(
    f"{METRICS_NAMESPACE}_model_inference_duration_seconds",
    "Model inference duration in seconds",
    ["model"],
    buckets=(1.0, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0),
)

model_token_usage_total = Counter(
    f"{METRICS_NAMESPACE}_model_token_usage_total",
    "Total model token usage",
    ["model", "type"],  # type = prompt | completion
)

active_builds = Gauge(
    f"{METRICS_NAMESPACE}_active_builds",
    "Number of currently active builds",
)

queue_depth = Gauge(
    f"{METRICS_NAMESPACE}_queue_depth",
    "Current depth of the job queue",
)

error_total = Counter(
    f"{METRICS_NAMESPACE}_error_total",
    "Total errors",
    ["service", "error_type"],
)


# ---------------------------------------------------------------------------
# PrometheusMiddleware  (FastAPI / ASGI)
# ---------------------------------------------------------------------------

class PrometheusMiddleware:
    """
    ASGI middleware that automatically collects:
    - http_requests_total  (method, endpoint, status_code)
    - http_request_duration_seconds  (method, endpoint)
    """

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        start = time.perf_counter()

        # Capture status_code from the response
        status_code = "unknown"

        async def send_wrapper(message):
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = str(message.get("status", 0))
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            status_code = "500"
            raise
        finally:
            duration = time.perf_counter() - start
            endpoint = request.url.path
            method = request.method
            http_requests_total.labels(
                method=method, endpoint=endpoint, status_code=status_code
            ).inc()
            http_request_duration_seconds.labels(
                method=method, endpoint=endpoint
            ).observe(duration)


# ---------------------------------------------------------------------------
# generate_latest export helper
# ---------------------------------------------------------------------------

def get_metrics_response():
    """Return (content_type, body) for the /metrics endpoint."""
    return CONTENT_TYPE_LATEST, generate_latest(REGISTRY)
