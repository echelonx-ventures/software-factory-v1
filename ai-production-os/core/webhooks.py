"""
Webhook System for AI Production OS.

Webhook registration, delivery, and retry logic.

Events:
- project.created
- project.completed
- project.failed
- build.started
- build.completed
- build.failed

Delivery:
- Async HTTP POST with JSON body
- HMAC-SHA256 signature (X-Signature header)
- Exponential backoff retry (3 attempts)
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import structlog
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger("webhooks")

# ---------------------------------------------------------------------------
# Valid events
# ---------------------------------------------------------------------------

VALID_EVENTS: set[str] = {
    "project.created",
    "project.completed",
    "project.failed",
    "build.started",
    "build.completed",
    "build.failed",
}

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

WEBHOOK_SECRET: str = os.getenv("WEBHOOK_SECRET", "webhook-dev-secret-change-me")
WEBHOOK_MAX_RETRIES: int = int(os.getenv("WEBHOOK_MAX_RETRIES", "3"))
WEBHOOK_TIMEOUT: int = int(os.getenv("WEBHOOK_TIMEOUT", "10"))

# ---------------------------------------------------------------------------
# Webhook registration
# ---------------------------------------------------------------------------


async def create_webhook(
    session: AsyncSession,
    org_id: str,
    url: str,
    events: List[str],
    secret: Optional[str] = None,
) -> str:
    """
    Register a new webhook.

    Parameters
    ----------
    session : AsyncSession
    org_id : str
    url : str
        HTTPS endpoint to POST events to.
    events : list[str]
        List of event types to subscribe to (e.g., ``["project.created"]``).
    secret : str | None
        Optional per-webhook secret (falls back to WEBHOOK_SECRET env var).

    Returns
    -------
    str
        The webhook UUID.

    Raises
    ------
    ValueError
        If any event type is invalid.
    """
    # Validate events
    invalid = set(events) - VALID_EVENTS
    if invalid:
        raise ValueError(
            f"Invalid event types: {', '.join(sorted(invalid))}. "
            f"Valid events: {', '.join(sorted(VALID_EVENTS))}"
        )

    webhook_id = str(uuid.uuid4())
    webhook_secret = secret or WEBHOOK_SECRET

    # Hash the secret so we never store it in plaintext
    secret_hash = hashlib.sha256(webhook_secret.encode()).hexdigest()

    try:
        await session.execute(
            text(
                "INSERT INTO webhooks (id, org_id, url, events, secret_hash, active) "
                "VALUES (:id, :org_id, :url, :events, :secret_hash, true)"
            ),
            {
                "id": uuid.UUID(webhook_id),
                "org_id": uuid.UUID(org_id),
                "url": url,
                "events": json.dumps(events),
                "secret_hash": secret_hash,
            },
        )
        await session.commit()
    except Exception:
        await session.rollback()
        raise

    logger.info("webhook_created", webhook_id=webhook_id, org_id=org_id, url=url)
    return webhook_id


async def delete_webhook(
    session: AsyncSession,
    webhook_id: str,
) -> bool:
    """
    Remove a webhook by ID.

    Returns
    -------
    bool
        ``True`` if deleted, ``False`` if not found.
    """
    result = await session.execute(
        text("DELETE FROM webhooks WHERE id = :wid RETURNING id"),
        {"wid": uuid.UUID(webhook_id)},
    )
    deleted = result.fetchone() is not None
    await session.commit()

    if deleted:
        logger.info("webhook_deleted", webhook_id=webhook_id)

    return deleted


async def list_webhooks(
    session: AsyncSession,
    org_id: str,
) -> List[Dict[str, Any]]:
    """
    List all active webhooks for an organization.

    Returns
    -------
    list[dict]
        ``[{"id": str, "url": str, "events": list, "active": bool, "created_at": str}, ...]``
    """
    result = await session.execute(
        text(
            "SELECT id, url, events, active, created_at FROM webhooks "
            "WHERE org_id = :org_id AND active = true "
            "ORDER BY created_at DESC"
        ),
        {"org_id": uuid.UUID(org_id)},
    )

    return [
        {
            "id": str(row[0]),
            "url": row[1],
            "events": json.loads(row[2]) if isinstance(row[2], str) else row[2],
            "active": row[3],
            "created_at": str(row[4]),
        }
        for row in result.fetchall()
    ]


# ---------------------------------------------------------------------------
# Webhook delivery
# ---------------------------------------------------------------------------


async def deliver_webhook(
    session: AsyncSession,
    event_type: str,
    payload: Dict[str, Any],
    org_id: Optional[str] = None,
) -> List[str]:
    """
    Deliver a webhook event to all registered webhooks.

    For each matching webhook, posts the event and records delivery status.

    Parameters
    ----------
    session : AsyncSession
    event_type : str
        Event type (e.g., ``"project.created"``).
    payload : dict
        Event payload data.
    org_id : str | None
        If provided, only deliver to this org's webhooks.

    Returns
    -------
    list[str]
        List of webhook IDs that were triggered.
    """
    if event_type not in VALID_EVENTS:
        logger.warning("invalid_event_type", event_type=event_type)
        return []

    # Find matching webhooks
    query = text(
        "SELECT id, url, events, secret_hash FROM webhooks WHERE active = true"
    )
    params: dict = {}
    if org_id:
        query = text(
            "SELECT id, url, events, secret_hash FROM webhooks "
            "WHERE org_id = :org_id AND active = true"
        )
        params = {"org_id": uuid.UUID(org_id)}

    result = await session.execute(query, params)
    webhooks = result.fetchall()

    delivered_ids: List[str] = []

    for wh_id, url, events_json, secret_hash in webhooks:
        wh_events = json.loads(events_json) if isinstance(events_json, str) else events_json
        if event_type not in wh_events:
            continue

        # Build the webhook event
        event_data = {
            "id": str(uuid.uuid4()),
            "type": event_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": payload,
        }

        # Compute HMAC signature
        body = json.dumps(event_data, separators=(",", ":"))
        signature = hmac.new(
            secret_hash.encode(), body.encode(), hashlib.sha256
        ).hexdigest()

        # Attempt delivery (async, fire-and-forget for simplicity)
        try:
            await _attempt_delivery(url, event_data, signature, str(wh_id))
            delivered_ids.append(str(wh_id))
        except Exception as exc:
            logger.error(
                "webhook_delivery_failed",
                webhook_id=str(wh_id),
                url=url,
                error=str(exc),
            )

    return delivered_ids


async def _attempt_delivery(
    url: str,
    event_data: Dict[str, Any],
    signature: str,
    webhook_id: str,
) -> None:
    """
    Attempt to deliver a webhook event via HTTP POST.

    Uses exponential backoff for retries (3 attempts).
    """
    import asyncio

    body = json.dumps(event_data).encode()
    headers = {
        "Content-Type": "application/json",
        "X-Webhook-Event": event_data["type"],
        "X-Webhook-ID": event_data["id"],
        "X-Signature": f"sha256={signature}",
    }

    import aiohttp

    last_error: Optional[Exception] = None

    for attempt in range(1, WEBHOOK_MAX_RETRIES + 1):
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=WEBHOOK_TIMEOUT)) as session:
                async with session.post(url, data=body, headers=headers) as resp:
                    if 200 <= resp.status < 300:
                        logger.info(
                            "webhook_delivered",
                            webhook_id=webhook_id,
                            event=event_data["type"],
                            attempt=attempt,
                        )
                        return
                    else:
                        last_error = Exception(f"HTTP {resp.status}")
                        logger.warning(
                            "webhook_response_error",
                            webhook_id=webhook_id,
                            status=resp.status,
                            attempt=attempt,
                        )
        except Exception as exc:
            last_error = exc
            logger.warning(
                "webhook_attempt_failed",
                webhook_id=webhook_id,
                attempt=attempt,
                error=str(exc),
            )

        # Exponential backoff: 1s, 2s, 4s
        if attempt < WEBHOOK_MAX_RETRIES:
            wait = 2 ** (attempt - 1)
            await asyncio.sleep(wait)

    # All attempts failed
    logger.error(
        "webhook_delivery_exhausted",
        webhook_id=webhook_id,
        event=event_data["type"],
        error=str(last_error),
    )


# ---------------------------------------------------------------------------
# Helper: fire-and-forget event wrapper for use in route handlers
# ---------------------------------------------------------------------------


async def fire_event(
    session: AsyncSession,
    event_type: str,
    payload: Dict[str, Any],
    org_id: Optional[str] = None,
) -> List[str]:
    """
    Convenience wrapper to deliver an event.

    This is the primary entry point for route handlers.

    Example:
        from core.webhooks import fire_event
        await fire_event(session, "project.created", {"project_id": pid, "name": name}, org_id)
    """
    return await deliver_webhook(session, event_type, payload, org_id)
