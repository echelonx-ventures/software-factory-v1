"""
Event store and async event dispatch for AI Production OS.

PostgreSQL serves as the primary event store; Redis Streams or RabbitMQ
serve as the transport layer for async dispatch.  All event types are
typed dataclasses with JSON-serialisable payloads.

Usage:
    from core.events import publish_event, Event, EventType

    await publish_event(session, EventType.BUILD_COMPLETED, {
        "project_id": "...",
        "build_id": "...",
    }, org_id="...")
"""

from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger("events")

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

REDIS_HOST: str = os.getenv("REDIS_HOST", "redis")
REDIS_PORT: int = int(os.getenv("REDIS_PORT", "6379"))
REDIS_PASSWORD: Optional[str] = os.getenv("REDIS_PASSWORD")
REDIS_STREAM_KEY: str = os.getenv("REDIS_STREAM_KEY", "aios:events:stream")
REDIS_STREAM_MAXLEN: int = int(os.getenv("REDIS_STREAM_MAXLEN", "10000"))

RABBITMQ_URL: str = os.getenv("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/")
EVENT_TRANSPORT: str = os.getenv("EVENT_TRANSPORT", "redis").lower()  # redis | rabbitmq | none

# ---------------------------------------------------------------------------
# Event types
# ---------------------------------------------------------------------------


class EventType(str, Enum):
    PROJECT_CREATED = "project.created"
    BUILD_STARTED = "build.started"
    BUILD_COMPLETED = "build.completed"
    BUILD_FAILED = "build.failed"
    BUILD_ARTIFACT_READY = "build.artifact_ready"
    QA_RUN_COMPLETED = "qa.run_completed"
    ORG_CREATED = "org.created"
    USER_REGISTERED = "user.registered"


# ---------------------------------------------------------------------------
# Event dataclass
# ---------------------------------------------------------------------------


@dataclass
class Event:
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    event_type: EventType | str = EventType.PROJECT_CREATED
    source: str = "api"
    payload: Dict[str, Any] = field(default_factory=dict)
    occurred_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    org_id: Optional[str] = None
    user_id: Optional[str] = None


# ---------------------------------------------------------------------------
# Primary store: persist to PostgreSQL
# ---------------------------------------------------------------------------


async def persist_event(session: AsyncSession, event: Event) -> str:
    """
    Write an event to the ``events`` table in PostgreSQL.

    Returns the event id.
    """
    await session.execute(
        text(
            "INSERT INTO events (id, event_type, source, payload, org_id, user_id, occurred_at, handled) "
            "VALUES (:id, :event_type, :source, :payload, :org_id, :user_id, :occurred_at, false)"
        ),
        {
            "id": event.id,
            "event_type": event.event_type if isinstance(event.event_type, str) else event.event_type.value,
            "source": event.source,
            "payload": json.dumps(asdict(event.payload) if hasattr(event.payload, "__dataclass_fields__") else event.payload),
            "org_id": event.org_id,
            "user_id": event.user_id,
            "occurred_at": event.occurred_at,
        },
    )
    return event.id


# ---------------------------------------------------------------------------
# Transport: Redis Stream or RabbitMQ
# ---------------------------------------------------------------------------


async def _dispatch_redis(event: Event) -> None:
    """Dispatch event via Redis Streams."""
    try:
        import redis
        client = redis.Redis(
            host=REDIS_HOST,
            port=REDIS_PORT,
            password=REDIS_PASSWORD or None,
            decode_responses=True,
            socket_connect_timeout=3,
            socket_timeout=3,
        )
        payload = {
            "id": event.id,
            "event_type": event.event_type if isinstance(event.event_type, str) else event.event_type.value,
            "source": event.source,
            "payload_json": json.dumps(event.payload),
            "occurred_at": event.occurred_at,
            "org_id": event.org_id or "",
            "user_id": event.user_id or "",
        }
        client.xadd(REDIS_STREAM_KEY, payload, maxlen=REDIS_STREAM_MAXLEN, approximate=True)
        logger.debug("event_dispatched_redis", event_id=event.id)
    except Exception as exc:
        logger.warning("event_dispatch_redis_failed", event_id=event.id, error=str(exc))


async def _dispatch_rabbitmq(event: Event) -> None:
    """Dispatch event via RabbitMQ."""
    try:
        import aio_pika
        connection = await aio_pika.connect_robust(RABBITMQ_URL)
        async with connection:
            channel = await connection.channel()
            exchange = await channel.declare_exchange("events", aio_pika.ExchangeType.TOPIC, durable=True)
            message = aio_pika.Message(
                body=json.dumps({
                    "id": event.id,
                    "event_type": event.event_type if isinstance(event.event_type, str) else event.event_type.value,
                    "source": event.source,
                    "payload": event.payload,
                    "occurred_at": event.occurred_at,
                }).encode(),
                content_type="application/json",
                message_id=event.id,
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            )
            routing_key = (event.event_type if isinstance(event.event_type, str) else event.event_type.value).replace(".", "_")
            await exchange.publish(message, routing_key=routing_key)
            logger.debug("event_dispatched_rabbitmq", event_id=event.id)
    except Exception as exc:
        logger.warning("event_dispatch_rabbitmq_failed", event_id=event.id, error=str(exc))


# ---------------------------------------------------------------------------
# Public API: publish (persist + dispatch)
# ---------------------------------------------------------------------------


async def publish_event(
    session: AsyncSession,
    event_type: EventType | str,
    payload: Dict[str, Any],
    *,
    source: str = "api",
    org_id: Optional[str] = None,
    user_id: Optional[str] = None,
) -> str:
    """
    Publish an event: persist to PostgreSQL and dispatch via transport.

    Returns the event id.
    """
    event = Event(
        event_type=event_type,
        source=source,
        payload=payload,
        org_id=org_id,
        user_id=user_id,
    )

    # 1. Persist
    await persist_event(session, event)
    await session.commit()

    # 2. Dispatch (best-effort)
    if EVENT_TRANSPORT == "rabbitmq":
        await _dispatch_rabbitmq(event)
    elif EVENT_TRANSPORT in ("redis", "none"):
        await _dispatch_redis(event)

    logger.info(
        "event_published",
        event_id=event.id,
        event_type=event.event_type,
        org_id=org_id,
    )
    return event.id


# ---------------------------------------------------------------------------
# Event query helpers
# ---------------------------------------------------------------------------


async def list_events(
    session: AsyncSession,
    event_type: Optional[str] = None,
    org_id: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> List[Dict[str, Any]]:
    """Query events from the store with optional filters."""
    conditions: List[str] = []
    params: Dict[str, Any] = {"limit": limit, "offset": offset}

    if event_type:
        conditions.append("event_type = :event_type")
        params["event_type"] = event_type
    if org_id:
        conditions.append("org_id = :org_id")
        params["org_id"] = org_id

    where = " AND ".join(conditions) if conditions else "1=1"

    result = await session.execute(
        text(
            f"SELECT id, event_type, source, payload, org_id, user_id, "
            f"occurred_at, handled FROM events "
            f"WHERE {where} "
            f"ORDER BY occurred_at DESC "
            f"LIMIT :limit OFFSET :offset"
        ),
        params,
    )

    rows = result.fetchall()
    return [
        {
            "id": str(r[0]),
            "event_type": r[1],
            "source": r[2],
            "payload": json.loads(r[3]) if isinstance(r[3], str) else r[3],
            "org_id": str(r[4]) if r[4] else None,
            "user_id": str(r[5]) if r[5] else None,
            "occurred_at": str(r[6]) if r[6] else None,
            "handled": r[7],
        }
        for r in rows
    ]


async def mark_event_handled(session: AsyncSession, event_id: str) -> bool:
    """Mark an event as handled."""
    result = await session.execute(
        text("UPDATE events SET handled = true WHERE id = :id AND handled = false"),
        {"id": event_id},
    )
    handled = (result.rowcount or 0) > 0
    if handled:
        await session.commit()
    return handled


# ---------------------------------------------------------------------------
# Redis Stream consumer helper (for worker-side processing)
# ---------------------------------------------------------------------------


async def consume_stream(
    consumer_group: str = "aios_handlers",
    consumer_name: str = "handler-1",
    batch_size: int = 10,
) -> List[Event]:
    """
    Read pending events from the Redis Stream for this consumer group.

    This is intended to be called by a background worker loop.
    """
    try:
        import redis
        client = redis.Redis(
            host=REDIS_HOST,
            port=REDIS_PORT,
            password=REDIS_PASSWORD or None,
            decode_responses=True,
            socket_connect_timeout=3,
            socket_timeout=3,
        )

        # Create consumer group if not exists
        try:
            client.xgroup_create(REDIS_STREAM_KEY, consumer_group, id="0", mkstream=True)
        except redis.exceptions.ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

        # Read pending + new entries
        entries = client.xreadgroup(
            consumer_group,
            consumer_name,
            {REDIS_STREAM_KEY: ">"},
            count=batch_size,
        )

        events: List[Event] = []
        if entries:
            for _, messages in entries:
                for msg_id, fields in messages:
                    event = Event(
                        id=fields["id"],
                        event_type=fields["event_type"],
                        source=fields["source"],
                        payload=json.loads(fields.get("payload_json", "{}")),
                        occurred_at=fields["occurred_at"],
                        org_id=fields.get("org_id") or None,
                        user_id=fields.get("user_id") or None,
                    )
                    events.append(event)
                    # Auto-ack
                    client.xack(REDIS_STREAM_KEY, consumer_group, msg_id)

        return events

    except Exception as exc:
        logger.warning("consume_stream_failed", error=str(exc))
        return []
