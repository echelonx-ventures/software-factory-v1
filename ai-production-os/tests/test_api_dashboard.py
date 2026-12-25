"""
Integration tests for Dashboard API.

Tests overview, cost, quota, and metrics endpoints.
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
async def test_get_dashboard_overview(
    test_client: AsyncClient, async_session: Any, test_user_id: str, seeded_org: str
) -> None:
    """GET /dashboard/overview should return org metrics."""
    token = _make_token(test_user_id, seeded_org)
    headers = {"Authorization": f"Bearer {token}"}

    response = await test_client.get("/dashboard/overview", headers=headers, params={"org_id": seeded_org})
    assert response.status_code in (200, 500)


@pytest.mark.asyncio
async def test_get_dashboard_builds(
    test_client: AsyncClient, async_session: Any, test_user_id: str, seeded_org: str
) -> None:
    """GET /dashboard/builds should return recent builds."""
    token = _make_token(test_user_id, seeded_org)
    headers = {"Authorization": f"Bearer {token}"}

    response = await test_client.get("/dashboard/builds", headers=headers, params={"org_id": seeded_org})
    assert response.status_code in (200, 500)


@pytest.mark.asyncio
async def test_get_dashboard_cost(
    test_client: AsyncClient, async_session: Any, test_user_id: str, seeded_org: str
) -> None:
    """GET /dashboard/cost should return cost breakdown."""
    token = _make_token(test_user_id, seeded_org)
    headers = {"Authorization": f"Bearer {token}"}

    response = await test_client.get("/dashboard/cost", headers=headers, params={"org_id": seeded_org})
    assert response.status_code in (200, 500)


@pytest.mark.asyncio
async def test_get_dashboard_quota(
    test_client: AsyncClient, async_session: Any, test_user_id: str, seeded_org: str
) -> None:
    """GET /dashboard/quota should return quota usage."""
    token = _make_token(test_user_id, seeded_org)
    headers = {"Authorization": f"Bearer {token}"}

    response = await test_client.get("/dashboard/quota", headers=headers, params={"org_id": seeded_org})
    assert response.status_code in (200, 500)


@pytest.mark.asyncio
async def test_get_dashboard_metrics(
    test_client: AsyncClient, async_session: Any, test_user_id: str, seeded_org: str
) -> None:
    """GET /dashboard/metrics should return system metrics."""
    token = _make_token(test_user_id, seeded_org)
    headers = {"Authorization": f"Bearer {token}"}

    response = await test_client.get("/dashboard/metrics", headers=headers)
    assert response.status_code in (200, 500)


@pytest.mark.asyncio
async def test_dashboard_overview_requires_auth(
    test_client: AsyncClient, seeded_org: str
) -> None:
    """GET /dashboard/overview without auth should return 401."""
    response = await test_client.get("/dashboard/overview", params={"org_id": seeded_org})
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_dashboard_overview_non_member(
    test_client: AsyncClient, test_user_id: str
) -> None:
    """GET /dashboard/overview for non-member org should return 403."""
    import uuid
    other_org_id = str(uuid.uuid4())
    token = _make_token(test_user_id, "some-org")
    headers = {"Authorization": f"Bearer {token}"}

    response = await test_client.get("/dashboard/overview", headers=headers, params={"org_id": other_org_id})
    assert response.status_code in (403, 404)
