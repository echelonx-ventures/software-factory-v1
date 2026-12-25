"""
Request validation layer with strict Pydantic models, query/path/header
parameter validation, request size limits, and JSON schema validation
for webhook payloads.

All validation errors follow a standard format:
{field, expected, received, message}

Configuration via environment variables:
- VALIDATION_ENABLED=True|False
- VALIDATION_MAX_BODY_SIZE=1048576 (1MB default)
- VALIDATION_MAX_BODY_BUILD=5242880 (5MB for build endpoints)
"""

from __future__ import annotations

import json
import os
import re
import uuid as _uuid
from enum import Enum
from typing import Any, Dict, List, Optional, Sequence, Tuple

import structlog
from pydantic import BaseModel, Field, ValidationError, field_validator

logger = structlog.get_logger("validation")

# ============================================================================
# Configuration
# ============================================================================

VALIDATION_ENABLED: bool = (
    os.getenv("VALIDATION_ENABLED", "True").lower() == "true"
)

MAX_BODY_SIZE: int = int(os.getenv("VALIDATION_MAX_BODY_SIZE", "1048576"))  # 1MB
MAX_BODY_SIZE_BUILD: int = int(os.getenv("VALIDATION_MAX_BODY_BUILD", "5242880"))  # 5MB

# ============================================================================
# Validation error model
# ============================================================================


class ValidationErrorDetail(BaseModel):
    """Single validation error detail."""
    field: str
    expected: str
    received: str
    message: str


class ValidationErrorResponse(BaseModel):
    """Standard validation error response."""
    error: str = "validation_error"
    details: List[ValidationErrorDetail]
    request_id: Optional[str] = None


# ============================================================================
# Body validation
# ============================================================================


def validate_body(
    body: Any,
    model: type[BaseModel],
) -> Tuple[Optional[BaseModel], Optional[ValidationErrorResponse]]:
    """
    Validate a request body against a Pydantic model.

    Returns (parsed_model, None) on success or (None, error_response) on failure.
    """
    if not VALIDATION_ENABLED:
        try:
            return model(**body) if isinstance(body, dict) else (body, None)
        except Exception:
            return body, None

    try:
        if isinstance(body, dict):
            parsed = model(**body)
        else:
            parsed = model.model_validate(body)
        return parsed, None
    except ValidationError as exc:
        errors: List[ValidationErrorDetail] = []
        for err in exc.errors():
            field = ".".join(str(loc) for loc in err.get("loc", ("body",)))
            errors.append(
                ValidationErrorDetail(
                    field=field,
                    expected=err.get("type", "unknown"),
                    received=str(err.get("input", ""))[:200],
                    message=err.get("msg", "Validation failed"),
                )
            )
        return None, ValidationErrorResponse(details=errors)


# ============================================================================
# Query parameter validation
# ============================================================================


def validate_query_params(
    params: Dict[str, Any],
    spec: Dict[str, Dict[str, Any]],
) -> List[ValidationErrorDetail]:
    """
    Validate query parameters against a specification.

    *spec* format::

        {
            "page": {"type": int, "min": 1, "default": 1},
            "per_page": {"type": int, "min": 1, "max": 100, "default": 20},
            "status": {"type": str, "choices": ["active", "archived"]},
        }

    Returns list of validation errors (empty if all valid).
    """
    errors: List[ValidationErrorDetail] = []

    for name, rules in spec.items():
        value = params.get(name)
        expected_type = rules.get("type", str)
        default = rules.get("default")

        if value is None:
            if default is not None:
                params[name] = default
            elif rules.get("required", False):
                errors.append(
                    ValidationErrorDetail(
                        field=f"query.{name}",
                        expected=f"{expected_type.__name__} (required)",
                        received="null",
                        message=f"Query parameter '{name}' is required",
                    )
                )
            continue

        # Type coercion
        try:
            if expected_type == int:
                value = int(value)
            elif expected_type == float:
                value = float(value)
            elif expected_type == bool:
                value = str(value).lower() in ("true", "1", "yes")
            else:
                value = str(value)
            params[name] = value
        except (ValueError, TypeError):
            errors.append(
                ValidationErrorDetail(
                    field=f"query.{name}",
                    expected=expected_type.__name__,
                    received=type(value).__name__,
                    message=f"Query parameter '{name}' must be a {expected_type.__name__}",
                )
            )
            continue

        # Range checks
        if "min" in rules and value < rules["min"]:
            errors.append(
                ValidationErrorDetail(
                    field=f"query.{name}",
                    expected=f">= {rules['min']}",
                    received=str(value),
                    message=f"Query parameter '{name}' must be >= {rules['min']}",
                )
            )

        if "max" in rules and value > rules["max"]:
            errors.append(
                ValidationErrorDetail(
                    field=f"query.{name}",
                    expected=f"<= {rules['max']}",
                    received=str(value),
                    message=f"Query parameter '{name}' must be <= {rules['max']}",
                )
            )

        # Enum / choices
        if "choices" in rules and value not in rules["choices"]:
            errors.append(
                ValidationErrorDetail(
                    field=f"query.{name}",
                    expected=f"One of {rules['choices']}",
                    received=str(value),
                    message=f"Query parameter '{name}' must be one of {rules['choices']}",
                )
            )

        # Regex format
        if "pattern" in rules and isinstance(value, str):
            if not re.fullmatch(rules["pattern"], value):
                errors.append(
                    ValidationErrorDetail(
                        field=f"query.{name}",
                        expected=f"pattern: {rules['pattern']}",
                        received=str(value),
                        message=f"Query parameter '{name}' format is invalid",
                    )
                )

    return errors


# ============================================================================
# Path parameter validation
# ============================================================================

_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.IGNORECASE,
)


def validate_uuid(value: str, name: str = "id") -> Optional[ValidationErrorDetail]:
    """Validate a UUID-formatted path parameter."""
    if not _UUID_RE.fullmatch(value):
        return ValidationErrorDetail(
            field=f"path.{name}",
            expected="UUID format (8-4-4-4-12 hex)",
            received=value,
            message=f"Path parameter '{name}' must be a valid UUID",
        )
    return None


def validate_string_length(
    value: str, name: str, min_len: int = 0, max_len: int = 256
) -> Optional[ValidationErrorDetail]:
    """Validate string length of a path parameter."""
    if len(value) < min_len:
        return ValidationErrorDetail(
            field=f"path.{name}",
            expected=f"min length {min_len}",
            received=str(len(value)),
            message=f"Path parameter '{name}' is too short (min {min_len})",
        )
    if len(value) > max_len:
        return ValidationErrorDetail(
            field=f"path.{name}",
            expected=f"max length {max_len}",
            received=str(len(value)),
            message=f"Path parameter '{name}' is too long (max {max_len})",
        )
    return None


def validate_path_param_uuid(value: str, name: str = "id") -> bool:
    """Quick check if a path param is UUID-formatted."""
    return _UUID_RE.fullmatch(value) is not None


# ============================================================================
# Header validation
# ============================================================================


def validate_required_headers(
    headers: Dict[str, str],
    required: Sequence[str],
) -> List[ValidationErrorDetail]:
    """Validate that required headers are present."""
    errors: List[ValidationErrorDetail] = []
    header_lower = {k.lower(): v for k, v in headers.items()}
    for h in required:
        if h.lower() not in header_lower:
            errors.append(
                ValidationErrorDetail(
                    field=f"header.{h}",
                    expected="present",
                    received="missing",
                    message=f"Required header '{h}' is missing",
                )
            )
    return errors


# ============================================================================
# Request size limit
# ============================================================================


def check_body_size(content_length: Optional[int], endpoint: str = "") -> Optional[ValidationErrorDetail]:
    """Check if the request body exceeds the configured limit."""
    if content_length is None:
        return None

    limit = MAX_BODY_SIZE
    if any(ep in endpoint for ep in ("/build", "/projects")):
        limit = MAX_BODY_SIZE_BUILD

    if content_length > limit:
        return ValidationErrorDetail(
            field="body",
            expected=f"< {limit} bytes",
            received=f"{content_length} bytes",
            message=f"Request body too large (limit: {limit} bytes, received: {content_length})",
        )
    return None


# ============================================================================
# JSON schema validation (webhook payloads)
# ============================================================================

# Pre-defined webhook payload schemas
WEBHOOK_SCHEMAS: Dict[str, Dict[str, Any]] = {
    "project.created": {
        "type": "object",
        "required": ["project_id", "name", "org_id"],
        "properties": {
            "project_id": {"type": "string"},
            "name": {"type": "string", "minLength": 1},
            "org_id": {"type": "string"},
            "timestamp": {"type": "string"},
        },
    },
    "build.started": {
        "type": "object",
        "required": ["project_id", "org_id"],
        "properties": {
            "project_id": {"type": "string"},
            "org_id": {"type": "string"},
            "timestamp": {"type": "string"},
        },
    },
    "build.completed": {
        "type": "object",
        "required": ["project_id", "org_id", "status"],
        "properties": {
            "project_id": {"type": "string"},
            "org_id": {"type": "string"},
            "status": {"type": "string", "enum": ["success", "failed"]},
            "timestamp": {"type": "string"},
        },
    },
}


def validate_webhook_payload(
    event_type: str,
    payload: Dict[str, Any],
) -> List[ValidationErrorDetail]:
    """
    Validate a webhook payload against the known schema for *event_type*.

    Simple built-in JSON schema validator (no external dependency).
    """
    errors: List[ValidationErrorDetail] = []
    schema = WEBHOOK_SCHEMAS.get(event_type)

    if schema is None:
        # No schema defined for this event type -- allow through
        return errors

    # Required fields
    for field in schema.get("required", []):
        if field not in payload:
            errors.append(
                ValidationErrorDetail(
                    field=f"webhook.{field}",
                    expected="present",
                    received="missing",
                    message=f"Webhook payload missing required field '{field}'",
                )
            )

    # Type checks
    properties = schema.get("properties", {})
    for field_name, field_schema in properties.items():
        if field_name not in payload:
            continue
        value = payload[field_name]
        expected_type = field_schema.get("type")

        type_ok = True
        if expected_type == "string" and not isinstance(value, str):
            type_ok = False
        elif expected_type == "integer" and not isinstance(value, int):
            type_ok = False
        elif expected_type == "number" and not isinstance(value, (int, float)):
            type_ok = False
        elif expected_type == "boolean" and not isinstance(value, bool):
            type_ok = False

        if not type_ok:
            errors.append(
                ValidationErrorDetail(
                    field=f"webhook.{field_name}",
                    expected=expected_type,
                    received=type(value).__name__,
                    message=f"Webhook field '{field_name}' must be {expected_type}",
                )
            )

        # Enum check
        if "enum" in field_schema and value not in field_schema["enum"]:
            errors.append(
                ValidationErrorDetail(
                    field=f"webhook.{field_name}",
                    expected=f"One of {field_schema['enum']}",
                    received=str(value),
                    message=f"Webhook field '{field_name}' must be one of {field_schema['enum']}",
                )
            )

    return errors
