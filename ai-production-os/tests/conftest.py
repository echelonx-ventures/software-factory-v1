"""
Shared pytest fixtures for AI Production OS test suite.

Provides async database fixtures, auth fixtures, Redis mocks, and
project creation helpers used across all test modules.
"""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from datetime import datetime, timezone, timedelta
from typing import Any, AsyncGenerator, Generator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from jose import jwt
from sqlalchemy.ext.asyncio import AsyncSession

# ---------------------------------------------------------------------------
# Environment setup for tests
# ---------------------------------------------------------------------------

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("DB_HOST", "localhost")
os.environ.setdefault("DB_NAME", "test_ai_os")
os.environ.setdefault("DB_USER", "postgres")
os.environ.setdefault("DB_PASSWORD", "postgres")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-do-not-use-in-production")
os.environ.setdefault("BILLING_ENABLED", "true")
os.environ.setdefault("WEBHOOK_SECRET", "test-webhook-secret")

SECRET_KEY = "test-secret-key-do-not-use-in-production"
ALGORITHM = "HS256"


# ---------------------------------------------------------------------------
# UUID helpers
# ---------------------------------------------------------------------------

def make_uuid() -> str:
    """Generate a new UUID string."""
    return str(uuid.uuid4())


# ---------------------------------------------------------------------------
# Async session fixture (SQLite in-memory for isolation)
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture(scope="function")
async def async_session() -> AsyncGenerator[Any, None]:
    """
    Provide an async SQLAlchemy session backed by SQLite in-memory.
    All tables are created before the test and dropped after.
    """
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
    from ai_production_os.core.models import Base

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
        await session.rollback()

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


# ---------------------------------------------------------------------------
# Auth fixtures
# ---------------------------------------------------------------------------

def _create_test_token(user_id: str | None = None, org_id: str | None = None,
                       extra_claims: dict | None = None) -> str:
    """Create a valid JWT for testing."""
    claims: dict[str, Any] = {"sub": user_id or make_uuid()}
    if org_id:
        claims["org_id"] = org_id
    if extra_claims:
        claims.update(extra_claims)
    return jwt.encode(claims, SECRET_KEY, algorithm=ALGORITHM)


def _create_expired_token(user_id: str | None = None) -> str:
    """Create an expired JWT for testing."""
    claims = {"sub": user_id or make_uuid(), "exp": datetime.now(timezone.utc) - timedelta(hours=1)}
    return jwt.encode(claims, SECRET_KEY, algorithm=ALGORITHM)


@pytest.fixture
def valid_token() -> str:
    """Generate a valid JWT token."""
    return _create_test_token()


@pytest.fixture
def valid_token_with_org() -> tuple[str, str, str]:
    """Generate a valid JWT with org_id. Returns (token, user_id, org_id)."""
    user_id = make_uuid()
    org_id = make_uuid()
    token = _create_test_token(user_id=user_id, org_id=org_id)
    return token, user_id, org_id


@pytest.fixture
def expired_token() -> str:
    """Generate an expired JWT token."""
    return _create_expired_token()


@pytest.fixture
def malformed_token() -> str:
    """Return a malformed JWT string."""
    return "not.a.valid.jwt.token"


# ---------------------------------------------------------------------------
# Test user fixture
# ---------------------------------------------------------------------------

@pytest.fixture
def test_user_id() -> str:
    return make_uuid()


@pytest.fixture
def test_org_id() -> str:
    return make_uuid()


# ---------------------------------------------------------------------------
# Database seed fixtures
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def seeded_org(async_session: AsyncSession, test_user_id: str, test_org_id: str) -> str:
    """
    Create a test organization with an owner membership.
    Returns the org_id.
    """
    from sqlalchemy import text

    await async_session.execute(
        text("INSERT INTO organizations (id, name, slug, owner_id, plan) VALUES (:id, :name, :slug, :owner_id, :plan)"),
        {"id": test_org_id, "name": "Test Org", "slug": "test-org", "owner_id": test_user_id, "plan": "starter"},
    )
    await async_session.execute(
        text("INSERT INTO org_members (org_id, user_id, role) VALUES (:org_id, :user_id, :role)"),
        {"org_id": test_org_id, "user_id": test_user_id, "role": "owner"},
    )
    await async_session.commit()
    return test_org_id


@pytest_asyncio.fixture
async def seeded_project(async_session: AsyncSession, test_user_id: str, test_org_id: str) -> str:
    """
    Create a test project. Returns project_id.
    Requires seeded_org fixture.
    """
    from sqlalchemy import text

    project_id = make_uuid()
    graph = {"nodes": [{"seq": 1, "module": "planning", "model": "phi4"}]}
    stack = {"frontend": "Next.js", "backend": "FastAPI"}

    await async_session.execute(
        text(
            "INSERT INTO projects (id, org_id, user_id, name, prompt, status, priority, graph, stack) "
            "VALUES (:id, :org_id, :user_id, :name, :prompt, :status, :priority, :graph, :stack)"
        ),
        {
            "id": project_id, "org_id": test_org_id, "user_id": test_user_id,
            "name": "Test Project", "prompt": "Build a test app",
            "status": "draft", "priority": 50,
            "graph": json.dumps(graph), "stack": json.dumps(stack),
        },
    )
    await async_session.commit()
    return project_id


@pytest_asyncio.fixture
async def growth_org(async_session: AsyncSession, test_user_id: str) -> str:
    """Create a growth-tier organization."""
    from sqlalchemy import text
    org_id = make_uuid()
    await async_session.execute(
        text("INSERT INTO organizations (id, name, slug, owner_id, plan) VALUES (:id, :name, :slug, :owner_id, :plan)"),
        {"id": org_id, "name": "Growth Org", "slug": "growth-org", "owner_id": test_user_id, "plan": "growth"},
    )
    await async_session.execute(
        text("INSERT INTO org_members (org_id, user_id, role) VALUES (:org_id, :user_id, :role)"),
        {"org_id": org_id, "user_id": test_user_id, "role": "owner"},
    )
    await async_session.commit()
    return org_id


@pytest_asyncio.fixture
async def enterprise_org(async_session: AsyncSession, test_user_id: str) -> str:
    """Create an enterprise-tier organization (unlimited)."""
    from sqlalchemy import text
    org_id = make_uuid()
    await async_session.execute(
        text("INSERT INTO organizations (id, name, slug, owner_id, plan) VALUES (:id, :name, :slug, :owner_id, :plan)"),
        {"id": org_id, "name": "Enterprise Org", "slug": "enterprise-org", "owner_id": test_user_id, "plan": "enterprise"},
    )
    await async_session.execute(
        text("INSERT INTO org_members (org_id, user_id, role) VALUES (:org_id, :user_id, :role)"),
        {"org_id": org_id, "user_id": test_user_id, "role": "owner"},
    )
    await async_session.commit()
    return org_id


# ---------------------------------------------------------------------------
# HTTP client fixture (FastAPI with auth override)
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def test_client() -> AsyncGenerator[AsyncClient, None]:
    """
    Create an httpx.AsyncClient for the FastAPI app.
    Uses TestClient-style override for auth middleware.
    """
    from ai_production_os.api.main import app

    transport = ASGITransport(app=app, base_url="http://test")
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


# ---------------------------------------------------------------------------
# Redis mock fixture
# ---------------------------------------------------------------------------

class MockRedis:
    """In-memory mock of redis.Redis for testing without a real Redis."""

    def __init__(self) -> None:
        self._data: dict = {}
        self._lists: dict[str, list] = {}
        self._hashes: dict[str, dict] = {}
        self._ttls: dict[str, float] = {}

    def lpush(self, key: str, *values: str) -> int:
        if key not in self._lists:
            self._lists[key] = []
        for v in values:
            self._lists[key].insert(0, v)
        return len(self._lists[key])

    def rpush(self, key: str, *values: str) -> int:
        if key not in self._lists:
            self._lists[key] = []
        for v in values:
            self._lists[key].append(v)
        return len(self._lists[key])

    def lpop(self, key: str) -> str | None:
        if key in self._lists and self._lists[key]:
            return self._lists[key].pop(0)
        return None

    def rpop(self, key: str) -> str | None:
        if key in self._lists and self._lists[key]:
            return self._lists[key].pop()
        return None

    def brpop(self, key: str, timeout: int = 5):
        result = self.lpop(key)
        if result:
            return (key, result)
        return None

    def llen(self, key: str) -> int:
        return len(self._lists.get(key, []))

    def lrange(self, key: str, start: int, end: int) -> list:
        lst = self._lists.get(key, [])
        if end == -1:
            return lst[start:]
        return lst[start:end + 1]

    def lrem(self, key: str, count: int, value: str) -> int:
        lst = self._lists.get(key, [])
        removed = 0
        new_lst = []
        for item in lst:
            if item == value and count > 0 and removed < abs(count):
                removed += 1
            else:
                new_lst.append(item)
        self._lists[key] = new_lst
        return removed

    def delete(self, *keys: str) -> int:
        count = 0
        for key in keys:
            if key in self._lists:
                del self._lists[key]
                count += 1
            if key in self._hashes:
                del self._hashes[key]
                count += 1
            if key in self._data:
                del self._data[key]
                count += 1
        return count

    def get(self, key: str) -> str | None:
        if key in self._ttls and self._ttls[key] < asyncio.get_event_loop().time():
            del self._data[key]
            del self._ttls[key]
            return None
        return self._data.get(key)

    def set(self, key: str, value: str, ex: int | None = None) -> None:
        self._data[key] = value
        if ex is not None:
            self._ttls[key] = asyncio.get_event_loop().time() + ex

    def ping(self) -> bool:
        return True

    def hset(self, key: str, field: str, value: str) -> None:
        if key not in self._hashes:
            self._hashes[key] = {}
        self._hashes[key][field] = value

    def hget(self, key: str, field: str) -> str | None:
        return self._hashes.get(key, {}).get(field)

    def hgetall(self, key: str) -> dict:
        return self._hashes.get(key, {})

    def hdel(self, key: str, *fields: str) -> int:
        h = self._hashes.get(key, {})
        count = 0
        for f in fields:
            if f in h:
                del h[f]
                count += 1
        return count

    def scard(self, key: str) -> int:
        return len(self._lists.get(key, []))

    def expire(self, key: str, seconds: int) -> bool:
        if key in self._data:
            self._ttls[key] = asyncio.get_event_loop().time() + seconds
            return True
        return False


@pytest.fixture
def mock_redis() -> MockRedis:
    return MockRedis()


# ---------------------------------------------------------------------------
# Billing events fixture
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def billing_event_factory(async_session: AsyncSession):
    """Factory fixture to create billing events."""
    from sqlalchemy import text

    created_ids: list[str] = []

    async def _create(
        org_id: str,
        event_type: str = "build",
        amount: float = 0.0,
        project_id: str | None = None,
        token_cost: int = 0,
    ) -> str:
        event_id = make_uuid()
        meta = json.dumps({"token_cost": token_cost}) if event_type == "build" else "{}"
        await async_session.execute(
            text(
                "INSERT INTO billing_events (id, org_id, project_id, event_type, amount, currency, meta) "
                "VALUES (:id, :org_id, :project_id, :event_type, :amount, 'USD', :meta)"
            ),
            {
                "id": event_id, "org_id": org_id, "project_id": project_id,
                "event_type": event_type, "amount": amount, "meta": meta,
            },
        )
        await async_session.commit()
        created_ids.append(event_id)
        return event_id

    yield _create

    # Cleanup not needed since session is dropped
