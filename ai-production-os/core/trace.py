"""
Request tracing / correlation ID middleware.

Adds X-Request-ID and X-Trace-ID headers to every request.
Propagates IDs through contextvars so structured logs include them.
"""

import os
import uuid
import time
from typing import Optional

import structlog
from starlette.types import ASGIApp, Scope, Receive, Send
from starlette.requests import Request


logger = structlog.get_logger("tracing")


class TraceMiddleware:
    """
    ASGI middleware for request tracing.

    - Reads X-Request-ID / X-Trace-ID from incoming headers (if present)
    - Generates missing IDs
    - Binds them to structlog contextvars
    - Returns them in response headers
    """

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope)

        request_id = request.headers.get("X-Request-ID", "")
        trace_id = request.headers.get("X-Trace-ID", "")

        if not request_id:
            request_id = str(uuid.uuid4())
        if not trace_id:
            trace_id = str(uuid.uuid4())

        # Bind into structlog context for all downstream logs
        structlog.contextvars.bind_contextvars(
            request_id=request_id,
            trace_id=trace_id,
            service=os.getenv("SERVICE_NAME", "ai-production-os"),
        )

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", request_id.encode()))
                headers.append((b"x-trace-id", trace_id.encode()))
                message["headers"] = headers
            elif message["type"] == "http.response.body":
                logger.info(
                    "request_trace",
                    method=request.method,
                    path=request.url.path,
                    request_id=request_id,
                    trace_id=trace_id,
                    body_size=len(message.get("body", b"")),
                )
            await send(message)

        await self.app(scope, receive, send_with_headers)


def propagate_request_id(current_id: Optional[str] = None) -> str:
    """Return current request_id, or generate one for worker processes."""
    if current_id:
        return current_id
    return str(uuid.uuid4())


def get_request_id() -> Optional[str]:
    """Retrieve the current request_id from contextvars."""
    return structlog.contextvars.get_contextvars().get("request_id")


def get_trace_id() -> Optional[str]:
    """Retrieve the current trace_id from contextvars."""
    return structlog.contextvars.get_contextvars().get("trace_id")
