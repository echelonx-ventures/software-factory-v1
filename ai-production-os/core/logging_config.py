"""
Structured logging system using structlog.

Provides JSON-format production logging and pretty dev logging with
automatic correlation ID injection via LoggingMiddleware.
"""

import logging
import sys
import os
from logging.handlers import RotatingFileHandler
from typing import Optional

import structlog
from starlette.types import ASGIApp, Scope, Receive, Send
from starlette.requests import Request


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
LOG_FORMAT = os.getenv("LOG_FORMAT", "json")  # "json" or "pretty"
LOG_FILE = os.getenv("LOG_FILE", "logs/app.log")
LOG_MAX_BYTES = int(os.getenv("LOG_MAX_BYTES", "10485760"))  # 10 MB
LOG_BACKUP_COUNT = int(os.getenv("LOG_BACKUP_COUNT", "5"))
SERVICE_NAME = os.getenv("SERVICE_NAME", "ai-production-os")


# ---------------------------------------------------------------------------
# Common processors
# ---------------------------------------------------------------------------

_common_processors = [
    structlog.contextvars.merge_contextvars,
    structlog.stdlib.filter_by_level,
    structlog.stdlib.add_logger_name,
    structlog.stdlib.add_log_level,
    structlog.stdlib.PositionalArgumentsFormatter(),
    structlog.processors.TimeStamper(fmt="iso"),
    structlog.processors.StackInfoRenderer(),
    structlog.processors.format_exc_info,
    structlog.processors.UnicodeDecoder(),
]


def _get_processor_chain():
    """Return the processor chain based on LOG_FORMAT."""
    if LOG_FORMAT == "pretty":
        chain = _common_processors + [
            structlog.dev.ConsoleRenderer(colors=True),
        ]
    else:
        chain = _common_processors + [
            structlog.processors.JSONRenderer()
        ]
    return chain


# ---------------------------------------------------------------------------
# LoggingMiddleware  (FastAPI / ASGI)
# ---------------------------------------------------------------------------

class LoggingMiddleware:
    """
    ASGI middleware that:
    - Extracts or generates request_id / trace_id headers
    - Sets them into structlog contextvars so every log line includes them
    - Logs request start / completion with duration_ms
    """

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope)

        # Correlation IDs
        request_id = request.headers.get("X-Request-ID", "")
        trace_id = request.headers.get("X-Trace-ID", "")

        import uuid
        if not request_id:
            request_id = str(uuid.uuid4())
        if not trace_id:
            trace_id = str(uuid.uuid4())

        # Inject into contextvars
        structlog.contextvars.bind_contextvars(
            request_id=request_id,
            trace_id=trace_id,
            service=SERVICE_NAME,
        )

        # Track timing
        import time
        start = time.perf_counter()

        async def send_with_header(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", request_id.encode()))
                headers.append((b"x-trace-id", trace_id.encode()))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_with_header)
        finally:
            duration_ms = (time.perf_counter() - start) * 1000
            status_code = scope.get("asgi", {}).get("http_version", "")
            structlog.contextvars.unbind("duration_ms")
            structlog.get_logger(SERVICE_NAME).info(
                "request_completed",
                method=request.method,
                path=request.url.path,
                duration_ms=round(duration_ms, 2),
                status_code=status_code,
            )


# ---------------------------------------------------------------------------
# Setup & get_logger
# ---------------------------------------------------------------------------

def _setup_logging():
    """Configure structlog + stdlib logging once."""

    # Configure stdlib root handler
    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, LOG_LEVEL, logging.INFO))

    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(getattr(logging, LOG_LEVEL, logging.INFO))
    root_logger.addHandler(console_handler)

    # File handler with rotation
    try:
        os.makedirs(os.path.dirname(LOG_FILE) or ".", exist_ok=True)
        file_handler = RotatingFileHandler(
            LOG_FILE,
            maxBytes=LOG_MAX_BYTES,
            backupCount=LOG_BACKUP_COUNT,
        )
        file_handler.setLevel(getattr(logging, LOG_LEVEL, logging.INFO))
        # Always JSON for file output
        file_formatter = logging.Formatter(
            '{"timestamp": "%(asctime)s", "level": "%(levelname)s", '
            '"logger": "%(name)s", "message": "%(message)s"}'
        )
        file_handler.setFormatter(file_formatter)
        root_logger.addHandler(file_handler)
    except (OSError, PermissionError):
        # Non-fatal if log dir doesn't exist yet
        pass

    # Processor chain
    processors = _get_processor_chain()

    structlog.configure(
        processors=processors,
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )


# Run setup on import
_setup_logging()


def get_logger(name: Optional[str] = None) -> structlog.stdlib.BoundLogger:
    """Return a structlog logger bound to the given name."""
    service = name or SERVICE_NAME
    return structlog.get_logger(service)
