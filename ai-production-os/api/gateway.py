"""
Central API Gateway: routing layer, request/response transformation,
compression, and error formatting.

Provides:
- Standard response envelope: {success, data, error, meta}
- Standard error format: {error: {code, message, details, request_id}}
- Pagination envelope for list endpoints
- Request body normalization
- Correlation ID propagation (X-Request-ID, X-Trace-ID, X-API-Version)
- Response compression (gzip, brotli) for responses > 1KB
"""

from __future__ import annotations

import asyncio
import gzip
import io
import json
import os
import time
from typing import Any, Dict, List, Optional, Tuple

import structlog
from starlette.responses import JSONResponse, Response

logger = structlog.get_logger("gateway")

# ============================================================================
# Configuration
# ============================================================================

COMPRESSION_ENABLED: bool = True
COMPRESSION_THRESHOLD: int = 1024  # 1KB
API_VERSION: str = os.getenv("API_VERSION", "v1")

# ============================================================================
# Response envelope
# ============================================================================


def success_response(
    data: Any,
    request_id: str,
    status_code: int = 200,
    meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Build a standard success envelope.

    Format::

        {
            "success": true,
            "data": <response_data>,
            "error": null,
            "meta": {
                "request_id": "...",
                "timestamp": "2024-...",
                "version": "v1"
            }
        }
    """
    base_meta = {
        "request_id": request_id,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "version": API_VERSION,
    }
    if meta:
        base_meta.update(meta)

    return {
        "success": True,
        "data": data,
        "error": None,
        "meta": base_meta,
    }


def error_response(
    code: str,
    message: str,
    request_id: str,
    details: Optional[Any] = None,
    status_code: int = 400,
) -> Tuple[Dict[str, Any], int]:
    """
    Build a standard error envelope.

    Format::

        {
            "success": false,
            "data": null,
            "error": {
                "code": "validation_error",
                "message": "Invalid input",
                "details": [...],
                "request_id": "..."
            },
            "meta": {
                "request_id": "...",
                "timestamp": "...",
                "version": "v1"
            }
        }
    """
    return (
        {
            "success": False,
            "data": None,
            "error": {
                "code": code,
                "message": message,
                "details": details,
                "request_id": request_id,
            },
            "meta": {
                "request_id": request_id,
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "version": API_VERSION,
            },
        },
        status_code,
    )


def pagination_response(
    data: List[Any],
    total: int,
    page: int,
    per_page: int,
    request_id: str,
    meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Build a paginated response envelope.

    Format::

        {
            "success": true,
            "data": [...],
            "error": null,
            "pagination": {
                "page": 1,
                "per_page": 20,
                "total": 150,
                "has_more": true
            },
            "meta": { ... }
        }
    """
    has_more = (page * per_page) < total

    return {
        "success": True,
        "data": data,
        "error": None,
        "pagination": {
            "page": page,
            "per_page": per_page,
            "total": total,
            "has_more": has_more,
        },
        "meta": {
            "request_id": request_id,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "version": API_VERSION,
            **(meta or {}),
        },
    }


# ============================================================================
# Request transformation
# ============================================================================


def normalize_body(body: bytes, content_type: str = "application/json") -> Any:
    """
    Parse and normalize a request body.

    For JSON: parse into dict, ensure consistent types.
    For other content types: return raw bytes.
    """
    if not body:
        return {}

    if "json" in content_type:
        try:
            parsed = json.loads(body)
            # Ensure dict (wrap non-dict JSON in a data field)
            if not isinstance(parsed, dict):
                return {"data": parsed}
            return parsed
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {"_raw": body.decode("utf-8", errors="replace")}

    return body


def extract_correlation_ids(
    headers: Dict[str, str],
) -> Tuple[str, str, str]:
    """
    Extract or generate correlation IDs from request headers.

    Returns (request_id, trace_id, api_version).
    """
    import uuid

    request_id = headers.get("X-Request-ID", headers.get("x-request-id", ""))
    trace_id = headers.get("X-Trace-ID", headers.get("x-trace-id", ""))
    api_version = headers.get("X-API-Version", headers.get("x-api-version", API_VERSION))

    if not request_id:
        request_id = str(uuid.uuid4())
    if not trace_id:
        trace_id = str(uuid.uuid4())

    return request_id, trace_id, api_version


# ============================================================================
# Response compression
# ============================================================================


def compress_response(
    body: bytes,
    accept_encoding: str = "",
) -> Tuple[bytes, Optional[str]]:
    """
    Compress response body if it exceeds the threshold and the client
    supports compression.

    Returns (compressed_body, encoding) where encoding is 'gzip', 'br', or None.
    """
    if len(body) < COMPRESSION_THRESHOLD:
        return body, None

    # Prefer brotli if supported, fall back to gzip
    if "br" in accept_encoding:
        try:
            import brotli
            return brotli.compress(body), "br"
        except ImportError:
            pass

    if "gzip" in accept_encoding:
        buf = io.BytesIO()
        with gzip.GzipFile(fileobj=buf, mode="wb") as gz:
            gz.write(body)
        return buf.getvalue(), "gzip"

    return body, None


def decompress_request(
    body: bytes,
    content_encoding: str = "",
) -> bytes:
    """
    Decompress a request body that was sent with Content-Encoding.
    """
    if not body or not content_encoding:
        return body

    if content_encoding == "gzip":
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(body), mode="rb") as gz:
                return gz.read()
        except Exception:
            return body

    if content_encoding == "br":
        try:
            import brotli
            return brotli.decompress(body)
        except ImportError:
            return body

    return body


# ============================================================================
# JSONResponse helper
# ============================================================================


def gateway_json_response(
    content: Any,
    status_code: int = 200,
    request_id: str = "",
    extra_headers: Optional[Dict[str, str]] = None,
) -> JSONResponse:
    """
    Create a JSONResponse wrapped in the standard gateway envelope.
    """
    if isinstance(content, dict) and "success" in content:
        # Already an envelope -- use as-is
        body = content
    else:
        body = success_response(content, request_id) if status_code < 400 else None
        if body is None:
            # Wrap non-dict content
            body = success_response(content, request_id)

    headers = {}
    if request_id:
        headers["X-Request-ID"] = request_id
        headers["X-API-Version"] = API_VERSION
    if extra_headers:
        headers.update(extra_headers)

    return JSONResponse(
        content=body,
        status_code=status_code,
        headers=headers,
    )
