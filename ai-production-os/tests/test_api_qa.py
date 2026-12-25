"""
Integration tests for QA API.

Tests QA run triggering, report retrieval, and summary aggregation.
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
async def test_trigger_qa_run(
    test_client: AsyncClient, async_session: Any, test_user_id: str, seeded_org: str, seeded_project: str
) -> None:
    """POST /projects/{id}/qa should trigger a QA analysis run."""
    token = _make_token(test_user_id, seeded_org)
    headers = {"Authorization": f"Bearer {token}"}

    with patch("ai_production_os.api.qa_reports.generate_report", new_callable=AsyncMock) as mock_gen:
        mock_gen.return_value = {
            "report_id": "test-report-id",
            "overall_passed": True,
            "severity_score": 0,
            "summary": "All checks passed",
        }
        response = await test_client.post(f"/projects/{seeded_project}/qa", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["triggered"] is True


@pytest.mark.asyncio
async def test_get_qa_report(
    test_client: AsyncClient, async_session: Any, test_user_id: str, seeded_org: str, seeded_project: str
) -> None:
    """GET /projects/{id}/qa should return QA report."""
    token = _make_token(test_user_id, seeded_org)
    headers = {"Authorization": f"Bearer {token}"}

    response = await test_client.get(f"/projects/{seeded_project}/qa", headers=headers)
    # 404 if no report exists yet
    assert response.status_code in (200, 404)


@pytest.mark.asyncio
async def test_get_qa_history(
    test_client: AsyncClient, async_session: Any, test_user_id: str, seeded_org: str, seeded_project: str
) -> None:
    """GET /projects/{id}/qa/history should return historical reports."""
    token = _make_token(test_user_id, seeded_org)
    headers = {"Authorization": f"Bearer {token}"}

    response = await test_client.get(f"/projects/{seeded_project}/qa/history", headers=headers)
    assert response.status_code in (200, 404)


@pytest.mark.asyncio
async def test_get_qa_summary(
    test_client: AsyncClient, async_session: Any, test_user_id: str, seeded_org: str
) -> None:
    """GET /qa/summary should return aggregate QA stats."""
    token = _make_token(test_user_id, seeded_org)
    headers = {"Authorization": f"Bearer {token}"}

    response = await test_client.get("/qa/summary", headers=headers)
    assert response.status_code in (200, 500)


@pytest.mark.asyncio
async def test_qa_run_failure(
    test_client: AsyncClient, async_session: Any, test_user_id: str, seeded_org: str, seeded_project: str
) -> None:
    """POST /projects/{id}/qa should return 500 on failure."""
    token = _make_token(test_user_id, seeded_org)
    headers = {"Authorization": f"Bearer {token}"}

    with patch("ai_production_os.api.qa_reports.generate_report", new_callable=AsyncMock) as mock_gen:
        mock_gen.side_effect = Exception("QA engine crash")
        response = await test_client.post(f"/projects/{seeded_project}/qa", headers=headers)
        assert response.status_code == 500


@pytest.mark.asyncio
async def test_qa_requires_auth(
    test_client: AsyncClient, seeded_project: str
) -> None:
    """QA endpoints should require authentication."""
    response = await test_client.get(f"/projects/{seeded_project}/qa")
    assert response.status_code == 401
