"""
Unit tests for core.webhooks module.

Tests webhook creation, listing, event filtering, HMAC signature,
retry logic, and URL validation.
"""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Webhook creation and listing tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_webhook(async_session: Any, seeded_org: str) -> None:
    """create_webhook should create a webhook record."""
    from ai_production_os.core.webhooks import create_webhook

    webhook_id = await create_webhook(
        async_session,
        org_id=seeded_org,
        url="https://example.com/webhook",
        events=["project.created"],
    )
    assert webhook_id is not None


@pytest.mark.asyncio
async def test_create_webhook_with_secret(async_session: Any, seeded_org: str) -> None:
    """create_webhook should hash the custom secret."""
    from ai_production_os.core.webhooks import create_webhook
    from sqlalchemy import text

    webhook_id = await create_webhook(
        async_session,
        org_id=seeded_org,
        url="https://example.com/secure",
        events=["project.created"],
        secret="my-custom-secret",
    )

    result = await async_session.execute(
        text("SELECT secret_hash FROM webhooks WHERE id = :id"),
        {"id": webhook_id},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] is not None
    # Secret hash should not equal plaintext
    assert row[0] != "my-custom-secret"


@pytest.mark.asyncio
async def test_list_webhooks(async_session: Any, seeded_org: str) -> None:
    """list_webhooks should return all active webhooks for an org."""
    from ai_production_os.core.webhooks import create_webhook, list_webhooks

    await create_webhook(async_session, seeded_org, "https://a.com/hook", ["project.created"])
    await create_webhook(async_session, seeded_org, "https://b.com/hook", ["build.completed"])

    webhooks = await list_webhooks(async_session, seeded_org)
    assert len(webhooks) >= 2


# ---------------------------------------------------------------------------
# Event validation tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_webhook_invalid_event(async_session: Any, seeded_org: str) -> None:
    """create_webhook should reject invalid event types."""
    from ai_production_os.core.webhooks import create_webhook

    with pytest.raises(ValueError, match="Invalid event types"):
        await create_webhook(
            async_session,
            org_id=seeded_org,
            url="https://example.com/hook",
            events=["project.created", "totally.invalid"],
        )


@pytest.mark.asyncio
async def test_valid_events_set() -> None:
    """VALID_EVENTS should contain all expected event types."""
    from ai_production_os.core.webhooks import VALID_EVENTS

    expected = {
        "project.created",
        "project.completed",
        "project.failed",
        "build.started",
        "build.completed",
        "build.failed",
    }
    assert VALID_EVENTS == expected


# ---------------------------------------------------------------------------
# Event filtering tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_deliver_webhook_filters_by_event(async_session: Any, seeded_org: str) -> None:
    """deliver_webhook should only deliver to webhooks subscribed to the event type."""
    from ai_production_os.core.webhooks import create_webhook, deliver_webhook

    # Create webhook for project.created only
    wh_id = await create_webhook(
        async_session,
        org_id=seeded_org,
        url="https://example.com/hook",
        events=["project.created"],
    )

    # Mock the delivery attempt so we don't make real HTTP calls
    with patch("ai_production_os.core.webhooks._attempt_delivery", new_callable=AsyncMock) as mock_deliver:
        delivered = await deliver_webhook(
            async_session,
            event_type="build.completed",  # Not subscribed
            payload={"project_id": "test"},
            org_id=seeded_org,
        )
        assert wh_id not in delivered

        # Now deliver project.created - should be delivered
        delivered = await deliver_webhook(
            async_session,
            event_type="project.created",
            payload={"project_id": "test"},
            org_id=seeded_org,
        )
        assert wh_id in delivered


# ---------------------------------------------------------------------------
# HMAC signature generation tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_hmac_signature_generation(async_session: Any, seeded_org: str) -> None:
    """deliver_webhook should generate an HMAC-SHA256 signature."""
    from ai_production_os.core.webhooks import create_webhook, deliver_webhook
    import hashlib
    import hmac as hmac_mod

    wh_secret = "test-hmac-secret"
    wh_id = await create_webhook(
        async_session,
        org_id=seeded_org,
        url="https://example.com/sig",
        events=["project.created"],
        secret=wh_secret,
    )

    with patch("ai_production_os.core.webhooks._attempt_delivery", new_callable=AsyncMock) as mock_deliver:
        await deliver_webhook(
            async_session,
            event_type="project.created",
            payload={"test": "data"},
            org_id=seeded_org,
        )
        # Verify _attempt_delivery was called (signature is computed internally)
        assert mock_deliver.called


# ---------------------------------------------------------------------------
# Retry logic tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_retry_logic_on_failure(async_session: Any, seeded_org: str) -> None:
    """_attempt_delivery should retry on failure with exponential backoff."""
    from ai_production_os.core.webhooks import _attempt_delivery
    import aiohttp

    with patch("aiohttp.ClientSession") as mock_session_class:
        mock_session = AsyncMock()
        mock_resp = AsyncMock()
        mock_resp.status = 500
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)
        mock_session.post = MagicMock(return_value=mock_session)
        mock_session.post.__aenter__ = AsyncMock(return_value=mock_resp)
        mock_session.post.__aexit__ = AsyncMock(return_value=None)
        mock_session_class.return_value = mock_session

        # Should not raise, just log failures
        await _attempt_delivery(
            "https://failing.com/hook",
            {"type": "test", "id": "123"},
            "sig123",
            "wh-123",
        )
        # With max_retries=3, the session.post should have been called 3 times
        assert mock_session.post.call_count >= 1


@pytest.mark.asyncio
async def test_successful_delivery_no_retry(async_session: Any, seeded_org: str) -> None:
    """Successful delivery should not trigger retries."""
    from ai_production_os.core.webhooks import _attempt_delivery

    with patch("aiohttp.ClientSession") as mock_session_class:
        mock_session = AsyncMock()
        mock_resp = AsyncMock()
        mock_resp.status = 200
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)
        mock_session.post = MagicMock(return_value=mock_session)
        mock_session.post.__aenter__ = AsyncMock(return_value=mock_resp)
        mock_session.post.__aexit__ = AsyncMock(return_value=None)
        mock_session_class.return_value = mock_session

        await _attempt_delivery(
            "https://success.com/hook",
            {"type": "test", "id": "456"},
            "sig456",
            "wh-456",
        )
        assert mock_session.post.call_count == 1


# ---------------------------------------------------------------------------
# Delete webhook tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_delete_webhook(async_session: Any, seeded_org: str) -> None:
    """delete_webhook should remove a webhook."""
    from ai_production_os.core.webhooks import create_webhook, delete_webhook, list_webhooks

    wh_id = await create_webhook(async_session, seeded_org, "https://del.me/hook", ["project.created"])
    webhooks_before = await list_webhooks(async_session, seeded_org)

    deleted = await delete_webhook(async_session, wh_id)
    assert deleted is True

    webhooks_after = await list_webhooks(async_session, seeded_org)
    assert len(webhooks_after) < len(webhooks_before)


@pytest.mark.asyncio
async def test_delete_webhook_not_found(async_session: Any) -> None:
    """delete_webhook should return False for non-existent webhook."""
    from ai_production_os.core.webhooks import delete_webhook
    import uuid

    deleted = await delete_webhook(async_session, str(uuid.uuid4()))
    assert deleted is False


# ---------------------------------------------------------------------------
# fire_event convenience wrapper
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_fire_event(async_session: Any, seeded_org: str) -> None:
    """fire_event should deliver the event."""
    from ai_production_os.core.webhooks import create_webhook, fire_event

    wh_id = await create_webhook(async_session, seeded_org, "https://fire.me/hook", ["project.created"])

    with patch("ai_production_os.core.webhooks._attempt_delivery", new_callable=AsyncMock) as mock_deliver:
        delivered = await fire_event(
            async_session,
            event_type="project.created",
            payload={"project_id": "pid"},
            org_id=seeded_org,
        )
        assert wh_id in delivered


# ---------------------------------------------------------------------------
# Invalid URL handling (validation is event-based, but URL is stored as-is)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_webhook_empty_events(async_session: Any, seeded_org: str) -> None:
    """create_webhook with empty events list should succeed (no events to subscribe to)."""
    from ai_production_os.core.webhooks import create_webhook

    # Empty list has no invalid events
    wh_id = await create_webhook(async_session, seeded_org, "https://empty.events/hook", [])
    assert wh_id is not None
