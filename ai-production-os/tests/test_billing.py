"""
Unit tests for core.billing module.

Tests quota checking, build recording, monthly usage aggregation,
monthly cost calculation, and enterprise unlimited tier behavior.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from sqlalchemy import text


# ---------------------------------------------------------------------------
# check_quota tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_check_quota_starter_under_limit(
    async_session: Any, seeded_org: str, test_user_id: str
) -> None:
    """Starter tier with 0 builds should be under the 10-build limit."""
    from ai_production_os.core.billing import check_quota

    result = await check_quota(async_session, seeded_org, resource="builds")
    assert result["allowed"] is True
    assert result["used"] == 0
    assert result["limit"] == 10
    assert result["plan"] == "starter"


@pytest.mark.asyncio
async def test_check_quota_growth_tier(
    async_session: Any, growth_org: str, test_user_id: str
) -> None:
    """Growth tier should have a 50-build limit."""
    from ai_production_os.core.billing import check_quota

    result = await check_quota(async_session, growth_org, resource="builds")
    assert result["allowed"] is True
    assert result["used"] == 0
    assert result["limit"] == 50


@pytest.mark.asyncio
async def test_check_quota_enterprise_unlimited(
    async_session: Any, enterprise_org: str, test_user_id: str
) -> None:
    """Enterprise tier should have no limit (None)."""
    from ai_production_os.core.billing import check_quota

    result = await check_quota(async_session, enterprise_org, resource="builds")
    assert result["allowed"] is True
    assert result["used"] == 0
    assert result["limit"] is None
    assert result["plan"] == "enterprise"


@pytest.mark.asyncio
async def test_check_quota_builds_exceeded(
    async_session: Any, seeded_org: str, test_user_id: str
) -> None:
    """After 10 builds, starter tier should exceed quota."""
    from ai_production_os.core.billing import check_quota

    # Insert 10 build events
    for _ in range(10):
        event_id = str(__import__("uuid").uuid4())
        await async_session.execute(
            text(
                "INSERT INTO billing_events (id, org_id, event_type, amount, currency, meta) "
                "VALUES (:id, :org_id, 'build', 0, 'USD', :meta)"
            ),
            {"id": event_id, "org_id": seeded_org, "meta": json.dumps({"token_cost": 100})},
        )
    await async_session.commit()

    result = await check_quota(async_session, seeded_org, resource="builds")
    assert result["allowed"] is False
    assert result["used"] == 10
    assert result["limit"] == 10


@pytest.mark.asyncio
async def test_check_quota_tokens(
    async_session: Any, seeded_org: str, test_user_id: str
) -> None:
    """Token quota check aggregates token_cost from build events."""
    from ai_production_os.core.billing import check_quota

    # Insert a build event with token_cost
    event_id = str(__import__("uuid").uuid4())
    await async_session.execute(
        text(
            "INSERT INTO billing_events (id, org_id, event_type, amount, currency, meta) "
            "VALUES (:id, :org_id, 'build', 0, 'USD', :meta)"
        ),
        {"id": event_id, "org_id": seeded_org, "meta": json.dumps({"token_cost": 50000})},
    )
    await async_session.commit()

    result = await check_quota(async_session, seeded_org, resource="tokens")
    assert result["allowed"] is True
    assert result["used"] == 50000
    # starter tokens_k = 100, so limit = 100 * 1000 = 100000
    assert result["limit"] == 100000


@pytest.mark.asyncio
async def test_check_quota_api_requests(
    async_session: Any, seeded_org: str, test_user_id: str
) -> None:
    """API request quota counts api_call events."""
    from ai_production_os.core.billing import check_quota

    event_id = str(__import__("uuid").uuid4())
    await async_session.execute(
        text(
            "INSERT INTO billing_events (id, org_id, event_type, amount, currency, meta) "
            "VALUES (:id, :org_id, 'api_call', 0, 'USD', :meta)"
        ),
        {"id": event_id, "org_id": seeded_org, "meta": "{}"},
    )
    await async_session.commit()

    result = await check_quota(async_session, seeded_org, resource="api_requests")
    assert result["allowed"] is True
    assert result["used"] == 1
    assert result["limit"] == 1_000_000


# ---------------------------------------------------------------------------
# record_build tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_record_build_writes_billing_event(
    async_session: Any, seeded_org: str, test_user_id: str
) -> None:
    """record_build should create a billing_events row with type='build'."""
    from ai_production_os.core.billing import record_build

    event_id = await record_build(
        async_session, seeded_org, token_cost=500, build_duration_ms=1200
    )
    assert event_id is not None

    result = await async_session.execute(
        text("SELECT event_type, amount, meta FROM billing_events WHERE id = :id"),
        {"id": event_id},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] == "build"
    assert row[2] is not None  # meta is present


@pytest.mark.asyncio
async def test_record_build_with_project_id(
    async_session: Any, seeded_org: str, seeded_project: str, test_user_id: str
) -> None:
    """record_build should link to project_id when provided."""
    from ai_production_os.core.billing import record_build

    event_id = await record_build(
        async_session, seeded_org, token_cost=200, build_duration_ms=500,
        project_id=seeded_project,
    )
    result = await async_session.execute(
        text("SELECT project_id FROM billing_events WHERE id = :id"),
        {"id": event_id},
    )
    row = result.fetchone()
    assert row is not None
    assert str(row[0]) == seeded_project


# ---------------------------------------------------------------------------
# get_monthly_usage tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_monthly_usage_empty(
    async_session: Any, seeded_org: str, test_user_id: str
) -> None:
    """get_monthly_usage for org with no events should return zeros."""
    from ai_production_os.core.billing import get_monthly_usage

    result = await get_monthly_usage(async_session, seeded_org)
    assert result["builds"] == 0
    assert result["tokens"] == 0
    assert result["api_requests"] == 0
    assert result["cost_usd"] == 0.0


@pytest.mark.asyncio
async def test_get_monthly_usage_with_events(
    async_session: Any, seeded_org: str, test_user_id: str
) -> None:
    """get_monthly_usage should aggregate builds, tokens, and api_calls."""
    from ai_production_os.core.billing import get_monthly_usage

    # Add 2 build events
    for i in range(2):
        await async_session.execute(
            text(
                "INSERT INTO billing_events (id, org_id, event_type, amount, currency, meta) "
                "VALUES (:id, :org_id, 'build', 1.50, 'USD', :meta)"
            ),
            {
                "id": str(__import__("uuid").uuid4()),
                "org_id": seeded_org,
                "meta": json.dumps({"token_cost": 1000}),
            },
        )
    # Add 1 api_call event
    await async_session.execute(
        text(
            "INSERT INTO billing_events (id, org_id, event_type, amount, currency, meta) "
            "VALUES (:id, :org_id, 'api_call', 0, 'USD', '{}')"
        ),
        {"id": str(__import__("uuid").uuid4()), "org_id": seeded_org},
    )
    await async_session.commit()

    result = await get_monthly_usage(async_session, seeded_org)
    assert result["builds"] == 2
    assert result["tokens"] == 2000  # 1000 * 2
    assert result["api_requests"] == 1
    assert result["cost_usd"] == pytest.approx(3.0)


# ---------------------------------------------------------------------------
# get_monthly_cost tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_monthly_cost_starter(
    async_session: Any, seeded_org: str, test_user_id: str
) -> None:
    """Monthly cost should include subscription + usage."""
    from ai_production_os.core.billing import get_monthly_cost

    result = await get_monthly_cost(async_session, seeded_org)
    assert result["subscription"] == 199.0  # starter cost
    assert result["usage"] == 0.0
    assert result["total"] == 199.0
    assert result["plan"] == "starter"


@pytest.mark.asyncio
async def test_get_monthly_cost_with_usage(
    async_session: Any, seeded_org: str, test_user_id: str
) -> None:
    """Monthly cost with usage events should add to total."""
    from ai_production_os.core.billing import get_monthly_cost

    # Add billing events
    await async_session.execute(
        text(
            "INSERT INTO billing_events (id, org_id, event_type, amount, currency, meta) "
            "VALUES (:id, :org_id, 'build', 5.50, 'USD', '{}')"
        ),
        {"id": str(__import__("uuid").uuid4()), "org_id": seeded_org},
    )
    await async_session.commit()

    result = await get_monthly_cost(async_session, seeded_org)
    assert result["subscription"] == 199.0
    assert result["usage"] == pytest.approx(5.50)
    assert result["total"] == pytest.approx(204.50)


# ---------------------------------------------------------------------------
# Enterprise unlimited tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_enterprise_check_quota_always_allowed(
    async_session: Any, enterprise_org: str, test_user_id: str
) -> None:
    """Enterprise tier should always be allowed (no quota limit)."""
    from ai_production_os.core.billing import check_quota

    # Add many build events - should still be allowed
    for i in range(50):
        await async_session.execute(
            text(
                "INSERT INTO billing_events (id, org_id, event_type, amount, currency, meta) "
                "VALUES (:id, :org_id, 'build', 0, 'USD', :meta)"
            ),
            {
                "id": str(__import__("uuid").uuid4()),
                "org_id": enterprise_org,
                "meta": json.dumps({"token_cost": 100}),
            },
        )
    await async_session.commit()

    result = await check_quota(async_session, enterprise_org, resource="builds")
    assert result["allowed"] is True
    assert result["limit"] is None


@pytest.mark.asyncio
async def test_enterprise_monthly_cost(
    async_session: Any, enterprise_org: str, test_user_id: str
) -> None:
    """Enterprise monthly cost should show $10,000 subscription."""
    from ai_production_os.core.billing import get_monthly_cost

    result = await get_monthly_cost(async_session, enterprise_org)
    assert result["subscription"] == 10000.0
    assert result["plan"] == "enterprise"


# ---------------------------------------------------------------------------
# Token quota exceeded returns False
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_token_quota_exceeded(
    async_session: Any, seeded_org: str, test_user_id: str
) -> None:
    """When tokens exceed limit, check_quota should return allowed=False."""
    from ai_production_os.core.billing import check_quota

    # starter has 100 tokens_k = 100,000 tokens
    # Add events with total token_cost > 100,000
    await async_session.execute(
        text(
            "INSERT INTO billing_events (id, org_id, event_type, amount, currency, meta) "
            "VALUES (:id, :org_id, 'build', 0, 'USD', :meta)"
        ),
        {
            "id": str(__import__("uuid").uuid4()),
            "org_id": seeded_org,
            "meta": json.dumps({"token_cost": 100001}),
        },
    )
    await async_session.commit()

    result = await check_quota(async_session, seeded_org, resource="tokens")
    assert result["allowed"] is False
