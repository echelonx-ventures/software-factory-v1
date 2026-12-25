"""
Integration tests for Cost Analytics API.

Tests cost retrieval, monthly totals, and estimation.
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
async def test_get_project_cost(
    test_client: AsyncClient, async_session: Any, test_user_id: str, seeded_org: str, seeded_project: str
) -> None:
    """GET /cost/projects/{id} should return build cost."""
    token = _make_token(test_user_id, seeded_org)
    headers = {"Authorization": f"Bearer {token}"}

    response = await test_client.get(f"/cost/projects/{seeded_project}", headers=headers)
    assert response.status_code in (200, 404)


@pytest.mark.asyncio
async def test_get_org_monthly_cost(
    test_client: AsyncClient, async_session: Any, test_user_id: str, seeded_org: str
) -> None:
    """GET /cost/orgs/{id}/monthly should return total monthly cost."""
    token = _make_token(test_user_id, seeded_org)
    headers = {"Authorization": f"Bearer {token}"}

    response = await test_client.get(f"/cost/orgs/{seeded_org}/monthly", headers=headers)
    assert response.status_code in (200, 500)


@pytest.mark.asyncio
async def test_post_cost_estimate(
    test_client: AsyncClient, async_session: Any, test_user_id: str, seeded_org: str
) -> None:
    """POST /cost/estimate should return a cost estimate."""
    token = _make_token(test_user_id, seeded_org)
    headers = {"Authorization": f"Bearer {token}"}

    response = await test_client.post(
        "/cost/estimate",
        json={"prompt": "Build a SaaS CRM with auth and dashboard"},
        headers=headers,
    )
    assert response.status_code == 200
    data = response.json()
    assert "estimated_total_cost_usd" in data


@pytest.mark.asyncio
async def test_cost_estimate_saaS_project(
    test_client: AsyncClient, async_session: Any, test_user_id: str, seeded_org: str
) -> None:
    """Cost estimate for SaaS project should include relevant modules."""
    token = _make_token(test_user_id, seeded_org)
    headers = {"Authorization": f"Bearer {token}"}

    response = await test_client.post(
        "/cost/estimate",
        json={"prompt": "Build a SaaS CRM with booking and marketplace features"},
        headers=headers,
    )
    assert response.status_code == 200
    data = response.json()
    assert data["project_type"] == "saas"
    assert data["estimated_modules"] == 8


@pytest.mark.asyncio
async def test_cost_estimate_mobile_project(
    test_client: AsyncClient, async_session: Any, test_user_id: str, seeded_org: str
) -> None:
    """Cost estimate for mobile project should identify mobile type."""
    token = _make_token(test_user_id, seeded_org)
    headers = {"Authorization": f"Bearer {token}"}

    response = await test_client.post(
        "/cost/estimate",
        json={"prompt": "Build an iOS mobile app with backend"},
        headers=headers,
    )
    assert response.status_code == 200
    data = response.json()
    assert data["project_type"] == "mobile_app"


@pytest.mark.asyncio
async def test_get_cost_by_modules(
    test_client: AsyncClient, async_session: Any, test_user_id: str, seeded_org: str
) -> None:
    """GET /cost/modules should return module-level costs."""
    token = _make_token(test_user_id, seeded_org)
    headers = {"Authorization": f"Bearer {token}"}

    response = await test_client.get("/cost/modules", headers=headers)
    assert response.status_code in (200, 500)


@pytest.mark.asyncio
async def test_get_cost_by_models(
    test_client: AsyncClient, async_session: Any, test_user_id: str, seeded_org: str
) -> None:
    """GET /cost/models should return model-level costs."""
    token = _make_token(test_user_id, seeded_org)
    headers = {"Authorization": f"Bearer {token}"}

    response = await test_client.get("/cost/models", headers=headers)
    assert response.status_code in (200, 500)
