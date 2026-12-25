"""
Global error handling for FastAPI services.

- Catches all unhandled exceptions
- Logs with full context (structured logging)
- Never exposes stack traces or file paths to clients
- Tracks error counts in Prometheus metrics
- Optional Sentry DSN integration via SENTRY_DSN env var
"""

import os
import sys
import traceback
from typing import Optional

import structlog
from starlette.requests import Request
from starlette.responses import JSONResponse
from fastapi import FastAPI

# Optional Sentry integration
try:
    import sentry_sdk
    SENTRY_DSN = os.getenv("SENTRY_DSN", "")
    if SENTRY_DSN:
        sentry_sdk.init(
            dsn=SENTRY_DSN,
            environment=os.getenv("ENVIRONMENT", "production"),
            traces_sample_rate=float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0.1")),
        )
except ImportError:
    sentry_sdk = None
    SENTRY_DSN = ""

from core.metrics import error_total


logger = structlog.get_logger("error_handler")


def _get_error_type(exc: Exception) -> str:
    """Return a safe error type string (class name only)."""
    return type(exc).__name__


def _mask_exception(exc: Exception) -> dict:
    """
    Return a safe, client-facing error dict.
    Never includes stack traces, file paths, or internal details.
    """
    return {
        "error": "Internal server error",
        "detail": "An unexpected error occurred. Please try again later.",
    }


async def global_exception_handler(request: Request, exc: Exception):
    """
    Catch-all exception handler for FastAPI.
    Logs the full exception context internally; returns a safe error to the client.
    """
    error_type = _get_error_type(exc)
    service = os.getenv("SERVICE_NAME", "ai-production-os")

    # Log the full exception with traceback for internal use
    logger.error(
        "unhandled_exception",
        error_type=error_type,
        error_message=str(exc),
        method=request.method,
        path=request.url.path,
        service=service,
        exc_info=exc,
    )

    # Track in Prometheus metrics
    error_total.labels(service=service, error_type=error_type).inc()

    # Send to Sentry if configured
    if sentry_sdk is not None and SENTRY_DSN:
        try:
            sentry_sdk.capture_exception(exc)
        except Exception:
            pass  # Never let Sentry failures affect the app

    return JSONResponse(
        status_code=500,
        content=_mask_exception(exc),
    )


def setup_error_handling(app: FastAPI):
    """Register the global exception handler on the given FastAPI app."""

    @app.exception_handler(Exception)
    async def handle_exception(request: Request, exc: Exception):
        return await global_exception_handler(request, exc)

    @app.exception_handler(ValueError)
    async def handle_value_error(request: Request, exc: ValueError):
        """ValueError is safe to expose."""
        logger.warning("value_error", error_message=str(exc))
        return JSONResponse(
            status_code=400,
            content={"error": "Validation error", "detail": str(exc)},
        )

    @app.exception_handler(TypeError)
    async def handle_type_error(request: Request, exc: TypeError):
        logger.warning("type_error", error_message=str(exc))
        return JSONResponse(
            status_code=400,
            content={"error": "Type error", "detail": "Invalid data type provided"},
        )
