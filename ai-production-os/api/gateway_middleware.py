"""
Gateway middleware: composes all gateway features into a single ASGI
middleware layer that wraps every request.

Features composed (in order):
1. Request ID assignment (X-Request-ID, X-Trace-ID)
2. API version extraction (X-API-Version)
3. Request body normalization and decompression
4. Idempotency check (for POST endpoints)
5. Rate limit check
6. Circuit breaker check (for Ollama-dependent endpoints)
7. Request validation
8. Bulkhead allocation
9. Response formatting (standard envelope)
10. Response compression
11. Error handling and formatting

All gateway decisions are logged for debugging.

Configuration via environment variables (all togglable):
- GATEWAY_ENABLED=True|False
- GATEWAY_RATE_LIMIT=True|False
- GATEWAY_CIRCUIT_BREAKER=True|False
- GATEWAY_IDEMPOTENCY=True|False
- GATEWAY_VALIDATION=True|False
- GATEWAY_BULKHEAD=True|False
- GATEWAY_COMPRESSION=True|False
- GATEWAY_API_KEYS=True|False
"""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from typing import Any, Callable, Dict, Optional

import structlog
from jose import JWTError, jwt
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

import structlog  # noqa: F811

# Internal modules
from api.gateway import (
    API_VERSION,
    compress_response,
    decompress_request,
    error_response,
    extract_correlation_ids,
    normalize_body,
    pagination_response,
    success_response,
)
from api.rate_limiter import check_rate_limit, resolve_tier
from api.circuit_breaker import CircuitOpenError, get_circuit_breaker
from api.idempotency import (
    body_hash,
    check_conflict,
    get_cached_response,
    is_idempotent_endpoint,
    store_response,
)
from api.validation import (
    check_body_size,
    validate_path_param_uuid,
)
from api.bulkhead import (
    BULKHEAD_ENABLED,
    PoolExhaustedError,
    PoolCategory,
    categorize_request,
    get_pool,
)
from auth.settings import ALGORITHM, SECRET_KEY
from api.api_keys import API_KEYS_ENABLED, authenticate, check_scopes

logger = structlog.get_logger("gateway_middleware")

# Only enable when the API is reachable solely through a proxy that sets
# X-Forwarded-For; otherwise clients could spoof their address.
TRUST_PROXY_HEADERS: bool = os.getenv("TRUST_PROXY_HEADERS", "false").lower() == "true"

# ============================================================================
# Feature toggles
# ============================================================================

GATEWAY_ENABLED: bool = (
    os.getenv("GATEWAY_ENABLED", "True").lower() == "true"
)
GATEWAY_RATE_LIMIT: bool = (
    os.getenv("GATEWAY_RATE_LIMIT", "True").lower() == "true"
)
GATEWAY_CIRCUIT_BREAKER: bool = (
    os.getenv("GATEWAY_CIRCUIT_BREAKER", "True").lower() == "true"
)
GATEWAY_IDEMPOTENCY: bool = (
    os.getenv("GATEWAY_IDEMPOTENCY", "True").lower() == "true"
)
GATEWAY_VALIDATION: bool = (
    os.getenv("GATEWAY_VALIDATION", "True").lower() == "true"
)
GATEWAY_BULKHEAD: bool = (
    os.getenv("GATEWAY_BULKHEAD", "True").lower() == "true"
)
GATEWAY_COMPRESSION: bool = (
    os.getenv("GATEWAY_COMPRESSION", "True").lower() == "true"
)
GATEWAY_API_KEYS: bool = (
    os.getenv("GATEWAY_API_KEYS", "True").lower() == "true"
)

# ============================================================================
# Request body reader
# ============================================================================


async def _read_body(receive: Receive) -> bytes:
    """Read the full request body from ASGI receive."""
    body = b""
    more = True
    while more:
        message = await receive()
        body += message.get("body", b"")
        more = message.get("more_body", False)
    return body


def _caller_identity(request: Request, auth_header: str) -> str:
    """Key for rate limiting: the verified user if signed in, else the client IP."""
    if auth_header.startswith("Bearer "):
        try:
            payload = jwt.decode(
                auth_header[7:], SECRET_KEY, algorithms=[ALGORITHM]
            )
            return f"user:{payload['sub']}"
        except (JWTError, KeyError):
            pass  # Invalid tokens are rejected downstream; count them by IP
    if TRUST_PROXY_HEADERS:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return f"ip:{forwarded.split(',')[0].strip()}"
    return f"ip:{request.client.host if request.client else 'unknown'}"


# ============================================================================
# Gateway middleware class
# ============================================================================


class GatewayMiddleware:
    """
    Outermost ASGI middleware that composes all gateway features.

    Add as the first middleware in main.py so it wraps all other middleware
    and endpoints.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not GATEWAY_ENABLED:
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        method = request.method
        path = request.url.path
        start = time.perf_counter()

        # ------------------------------------------------------------------
        # 1. Generate / extract correlation IDs
        # ------------------------------------------------------------------
        headers_dict = dict(request.headers)
        request_id = headers_dict.get("x-request-id", str(uuid.uuid4()))
        trace_id = headers_dict.get("x-trace-id", str(uuid.uuid4()))
        api_version = headers_dict.get("x-api-version", API_VERSION)

        # Bind contextvars for logging
        structlog.contextvars.bind_contextvars(
            request_id=request_id,
            trace_id=trace_id,
            service=os.getenv("SERVICE_NAME", "ai-production-os"),
        )

        logger.debug(
            "gateway_request_start",
            method=method,
            path=path,
            request_id=request_id,
        )

        # ------------------------------------------------------------------
        # 2. Read and decompress body
        # ------------------------------------------------------------------
        raw_body = await _read_body(receive)
        content_encoding = headers_dict.get("content-encoding", "")
        body = decompress_request(raw_body, content_encoding)

        # ------------------------------------------------------------------
        # 3. Validate body size
        # ------------------------------------------------------------------
        if GATEWAY_VALIDATION:
            content_length = int(headers_dict.get("content-length", 0))
            size_error = check_body_size(content_length or None, path)
            if size_error:
                error_body, status = error_response(
                    code="payload_too_large",
                    message=size_error.message,
                    request_id=request_id,
                    details={"field": size_error.field},
                    status_code=413,
                )
                await _send_json(send, status, error_body, request_id)
                return

        # ------------------------------------------------------------------
        # 5. API Key authentication (fallback to JWT via downstream)
        # ------------------------------------------------------------------
        auth_header = headers_dict.get("authorization", "")
        auth_method = "jwt"
        auth_principal: Optional[Dict[str, Any]] = None

        if GATEWAY_API_KEYS and auth_header.startswith("Bearer sk_factory_"):
            api_key = auth_header.split(" ", 1)[-1]
            key_info = authenticate(api_key)
            if key_info:
                auth_principal = key_info
                auth_method = "api_key"
                logger.debug(
                    "gateway_api_key_auth",
                    org_id=key_info.get("org_id"),
                    scopes=key_info.get("scopes"),
                )
            else:
                error_body, status = error_response(
                    code="unauthorized",
                    message="Invalid API key",
                    request_id=request_id,
                    status_code=401,
                )
                await _send_json(send, status, error_body, request_id)
                return

        # ------------------------------------------------------------------
        # 6. Rate limiting
        # ------------------------------------------------------------------
        if auth_principal and auth_principal.get("org_id"):
            caller = str(auth_principal["org_id"])
        else:
            caller = _caller_identity(request, auth_header)
        rl_headers: Dict[str, str] = {}

        if GATEWAY_RATE_LIMIT:
            allowed, rl_headers = check_rate_limit(
                org_id=caller,
                endpoint=path,
                method=method,
            )
            if not allowed:
                retry_after = rl_headers.get("Retry-After", "60")
                error_body, status = error_response(
                    code="rate_limit_exceeded",
                    message="Rate limit exceeded. Try again later.",
                    request_id=request_id,
                    details={"retry_after": int(retry_after)},
                    status_code=429,
                )
                await _send_json(
                    send, status, error_body, request_id,
                    extra_headers=rl_headers,
                )
                return

        # ------------------------------------------------------------------
        # 7. Idempotency (POST with an Idempotency-Key header)
        # ------------------------------------------------------------------
        idempotency_key: Optional[str] = headers_dict.get("idempotency-key", "")
        if (
            GATEWAY_IDEMPOTENCY
            and method == "POST"
            and idempotency_key
            and is_idempotent_endpoint(method, path)
        ):
            # Scoped to the credential, so one caller can never replay another's
            idempotency_key = body_hash(
                f"{auth_header}|{headers_dict.get('x-api-key', '')}|{path}|{idempotency_key}".encode()
            )

            # Check for conflict (same key, different body)
            conflict_err = check_conflict(idempotency_key, body_hash(body))
            if conflict_err:
                error_body, status = error_response(
                    code="idempotency_conflict",
                    message=conflict_err,
                    request_id=request_id,
                    status_code=409,
                )
                await _send_json(send, status, error_body, request_id)
                return

            # Check for cached response
            cached = get_cached_response(idempotency_key)
            if cached:
                logger.info(
                    "gateway_idempotency_cache_hit",
                    key=idempotency_key[:16],
                    path=path,
                )
                await _send_json(
                    send,
                    cached["status_code"],
                    json.loads(cached["body"]),
                    request_id,
                    extra_headers=cached.get("headers", {}),
                )
                return

        # ------------------------------------------------------------------
        # 7. Circuit breaker (for Ollama-dependent endpoints)
        # ------------------------------------------------------------------
        if GATEWAY_CIRCUIT_BREAKER:
            ollama_endpoints = ("/analyze", "/schedule")
            if any(ep in path for ep in ollama_endpoints):
                cb = get_circuit_breaker("ollama")
                if not cb.is_available():
                    error_body, status = error_response(
                        code="service_unavailable",
                        message="AI service is temporarily unavailable. Please try again later.",
                        request_id=request_id,
                        status_code=503,
                    )
                    await _send_json(send, status, error_body, request_id)
                    return

        # ------------------------------------------------------------------
        # 9. Path validation (UUID format for {id} params)
        # ------------------------------------------------------------------
        if GATEWAY_VALIDATION:
            parts = path.strip("/").split("/")
            for part in parts:
                if len(part) == 36 and "-" in part:
                    # Looks like a UUID -- validate format
                    if not validate_path_param_uuid(part):
                        error_body, status = error_response(
                            code="invalid_uuid",
                            message=f"Invalid UUID format in path: {part}",
                            request_id=request_id,
                            details={"field": f"path.{part}", "expected": "UUID"},
                            status_code=400,
                        )
                        await _send_json(send, status, error_body, request_id)
                        return

        # ------------------------------------------------------------------
        # 8. Bulkhead isolation
        # ------------------------------------------------------------------
        pool_category = categorize_request(method, path)
        if GATEWAY_BULKHEAD:
            pool = get_pool(pool_category)
            # Takes a slot, given back once the app has produced its response
            if not pool.acquire(timeout=0):
                error_body, status = error_response(
                    code="resource_exhausted",
                    message=f"{pool_category.value} pool is at capacity. Try again later.",
                    request_id=request_id,
                    status_code=429,
                )
                await _send_json(send, status, error_body, request_id)
                return

        # ------------------------------------------------------------------
        # Pass request to inner app (preserving body via receive override)
        # ------------------------------------------------------------------
        body_index = 0
        body_chunks = [body] if body else []

        async def receive_override() -> dict:
            nonlocal body_index
            if body_index < len(body_chunks):
                chunk = body_chunks[body_index]
                body_index += 1
                return {"type": "http.request", "body": chunk, "more_body": False}
            return {"type": "http.request", "body": b"", "more_body": False}

        # ------------------------------------------------------------------
        # 10. Call downstream + capture response
        # ------------------------------------------------------------------
        response_status: int = 200
        response_headers: list = []
        response_body_chunks: list = []

        async def send_wrapper(message: dict) -> None:
            nonlocal response_status, response_headers
            if message["type"] == "http.response.start":
                response_status = message.get("status", 200)
                response_headers = list(message.get("headers", []))
            elif message["type"] == "http.response.body":
                response_body_chunks.append(message.get("body", b""))

        try:
            await self.app(scope, receive_override, send_wrapper)
        except Exception as exc:
            duration_ms = (time.perf_counter() - start) * 1000
            logger.error(
                "gateway_request_error",
                method=method,
                path=path,
                request_id=request_id,
                error=str(exc),
                duration_ms=round(duration_ms, 2),
            )
            error_body, status = error_response(
                code="internal_error",
                message="An unexpected error occurred.",
                request_id=request_id,
                status_code=500,
            )
            await _send_json(send, status, error_body, request_id)
            return
        finally:
            if GATEWAY_BULKHEAD:
                pool.release()

        # ------------------------------------------------------------------
        # 11. Transform response into envelope
        # ------------------------------------------------------------------
        full_body = b"".join(response_body_chunks)

        # Try to parse as JSON for envelope wrapping
        try:
            parsed = json.loads(full_body)
        except (json.JSONDecodeError, ValueError):
            parsed = None

        # Machine-read documents with a format of their own are passed through
        if path in ("/openapi.json", "/health"):
            parsed = None

        if parsed is not None and isinstance(parsed, dict):
            # Already has 'success' key = already an envelope
            if "success" not in parsed:
                # Wrap in envelope
                if response_status < 400:
                    envelope = success_response(parsed, request_id)
                else:
                    detail = parsed.get("detail", "")
                    code = parsed.get("error", "error")
                    # Structured details keep their shape for clients to render
                    details = None
                    message = str(detail)
                    if isinstance(detail, dict):
                        details = detail
                        message = str(detail.get("message", "Request failed"))
                    elif isinstance(detail, list):
                        details = {"errors": detail}
                        message = "; ".join(
                            str(e.get("msg", e)) if isinstance(e, dict) else str(e)
                            for e in detail
                        )
                    envelope, _ = error_response(
                        code=str(code),
                        message=message,
                        details=details,
                        request_id=request_id,
                        status_code=response_status,
                    )
                    response_status = 200 if response_status < 400 else response_status
                full_body = json.dumps(envelope).encode()
        elif parsed is not None and isinstance(parsed, list):
            # List response -> wrap in envelope
            envelope = success_response(parsed, request_id)
            full_body = json.dumps(envelope).encode()

        # ------------------------------------------------------------------
        # 12. Idempotency: cache successful POST responses
        # ------------------------------------------------------------------
        if (
            GATEWAY_IDEMPOTENCY
            and method == "POST"
            and idempotency_key
            and is_idempotent_endpoint(method, path)
            and 200 <= response_status < 300
        ):
            store_response(
                idempotency_key,
                response_status,
                full_body.decode("utf-8", errors="replace"),
                {k.decode(): v.decode() for k, v in response_headers},
            )

        # ------------------------------------------------------------------
        # 13. Add rate limit headers if they were checked
        # ------------------------------------------------------------------
        extra_headers_dict: Dict[str, str] = {
            "X-Request-ID": request_id,
            "X-Trace-ID": trace_id,
            "X-API-Version": api_version,
        }
        if GATEWAY_RATE_LIMIT:
            extra_headers_dict.update(rl_headers)

        # ------------------------------------------------------------------
        # 14. Compress response if large enough
        # ------------------------------------------------------------------
        accept_encoding = headers_dict.get("accept-encoding", "")
        if GATEWAY_COMPRESSION:
            compressed, encoding = compress_response(full_body, accept_encoding)
            if encoding:
                full_body = compressed
                extra_headers_dict["Content-Encoding"] = encoding

        # ------------------------------------------------------------------
        # 15. Send final response
        # ------------------------------------------------------------------
        duration_ms = (time.perf_counter() - start) * 1000
        logger.info(
            "gateway_request_complete",
            method=method,
            path=path,
            status=response_status,
            request_id=request_id,
            duration_ms=round(duration_ms, 2),
            body_size=len(full_body),
        )

        # Build final headers
        final_headers = list(response_headers)
        # Remove existing X-Request-ID, X-Trace-ID, X-API-Version to avoid dupes
        final_headers = [
            (k, v) for k, v in final_headers
            if k.decode().lower() not in (
                "x-request-id", "x-trace-id", "x-api-version",
                "content-encoding", "content-length",
            )
        ]
        # The body may have been wrapped or compressed since the app sized it
        if response_status not in (204, 304):
            final_headers.append((b"content-length", str(len(full_body)).encode()))
        for k, v in extra_headers_dict.items():
            final_headers.append((k.encode(), v.encode()))

        await send({
            "type": "http.response.start",
            "status": response_status,
            "headers": final_headers,
        })
        await send({
            "type": "http.response.body",
            "body": full_body,
        })


# ============================================================================
# Helper: send JSON response directly
# ============================================================================


async def _send_json(
    send: Send,
    status: int,
    body: Dict[str, Any],
    request_id: str,
    extra_headers: Optional[Dict[str, str]] = None,
) -> None:
    """Send a JSON response directly (for early rejections)."""
    headers = [
        (b"content-type", b"application/json"),
        (b"x-request-id", request_id.encode()),
    ]
    if extra_headers:
        for k, v in extra_headers.items():
            headers.append((k.encode(), v.encode()))

    await send({
        "type": "http.response.start",
        "status": status,
        "headers": headers,
    })
    await send({
        "type": "http.response.body",
        "body": json.dumps(body).encode(),
    })
