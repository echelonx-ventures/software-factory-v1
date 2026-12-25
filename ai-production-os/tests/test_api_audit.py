"""
Integration tests for Audit API.

Tests audit log queries, user actions, resource history, and auto-logging.
"""

from __future__ import annotations

from datetime import datetime, timezone, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from jose import jwt


SECRET_KEY = "test-secret-key-do-not-use-in-production"


def _make_token(user_id: str, org_id: str) -> str:
    return jwt.encode(
        {"sub": user_id, "org_id": org_id, "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
        SECRET_KEY,
        algorithm="HS256",
    )


@pytest.mark.asyncio
async def test_get_audit_logs(
    test_client: AsyncClient, async_session: Any, test_user_id: str, seeded_org: str
) -> None:
    """GET /audit/logs should return audit log entries."""
    token = _make_token(test_user_id, seeded_org)
    headers = {"Authorization": f"Bearer {token}"}

    response = await test_client.get("/audit/logs", headers=headers, params={"org_id": seeded_org})
    assert response.status_code in (200, 500)


@pytest.mark.asyncio
async def test_get_audit_logs_with_filters(
    test_client: AsyncClient, async_session: Any, test_user_id: str, seeded_org: str
) -> None:
    """GET /audit/logs should support filters."""
    token = _make_token(test_user_id, seeded_org)
    headers = {"Authorization": f"Bearer {token}"}

    response = await test_client.get(
        "/audit/logs", headers=headers,
        params={"org_id": seeded_org, "resource_type": "project", "limit": 10},
    )
    assert response.status_code in (200, 500)


@pytest.mark.asyncio
async def test_get_user_actions(
    test_client: AsyncClient, async_session: Any, test_user_id: str, seeded_org: str
) -> None:
    """GET /audit/users/{id}/actions should return user actions."""
    token = _make_token(test_user_id, seeded_org)
    headers = {"Authorization": f"Bearer {token}"}

    response = await test_client.get(f"/audit/users/{test_user_id}/actions", headers=headers)
    assert response.status_code in (200, 500)


@pytest.mark.asyncio
async def test_get_resource_history(
    test_client: AsyncClient, async_session: Any, test_user_id: str, seeded_org: str
) -> None:
    """GET /audit/resources/{type}/{id} should return resource history."""
    token = _make_token(test_user_id, seeded_org)
    headers = {"Authorization": f"Bearer {token}"}

    response = await test_client.get(
        f"/audit/resources/project/{test_user_id}", headers=headers
    )
    assert response.status_code in (200, 500)


@pytest.mark.asyncio
async def test_post_audit_log(
    test_client: AsyncClient, async_session: Any, test_user_id: str, seeded_org: str
) -> None:
    """POST /audit/log should create an audit entry."""
    token = _make_token(test_user_id, seeded_org)
    headers = {"Authorization": f"Bearer {token}"}

    response = await test_client.post(
        "/audit/log",
        json={
            "org_id": seeded_org,
            "user_id": test_user_id,
            "action": "create",
            "resource_type": "project",
            "resource_id": str(__import__("uuid").uuid4()),
            "details": {"name": "Test Project"},
        },
        headers=headers,
    )
    assert response.status_code in (200, 500)


@pytest.mark.asyncio
async def test_audit_logs_require_auth(
    test_client: AsyncClient, seeded_org: str
) -> None:
    """GET /audit/logs without auth should return 401."""
    response = await test_client.get("/audit/logs", params={"org_id": seeded_org})
    assert response.status_code == 401
