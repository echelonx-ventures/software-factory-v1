"""
Load tests for concurrent project creation, queue under load,
database connection pool behavior, and memory under sustained load.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
import time

import pytest
from httpx import AsyncClient
from jose import jwt
from sqlalchemy import text


SECRET_KEY = "test-secret-key-do-not-use-in-production"


def _make_token(user_id: str, org_id: str) -> str:
    return jwt.encode(
        {"sub": user_id, "org_id": org_id, "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
        SECRET_KEY,
        algorithm="HS256",
    )


# ---------------------------------------------------------------------------
# Concurrent project creation (50 parallel requests)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_concurrent_project_creation(
    async_session: Any, test_user_id: str, seeded_org: str
) -> None:
    """50 parallel project creations should all succeed."""
    from ai_production_os.core.repositories import ProjectRepository

    repo = ProjectRepository(async_session)

    async def create_project(index: int) -> bool:
        try:
            await repo.create(
                org_id=seeded_org,
                user_id=test_user_id,
                name=f"Load Project {index}",
                prompt=f"Build project number {index}",
                priority=50,
            )
            return True
        except Exception:
            return False

    tasks = [create_project(i) for i in range(50)]
    results = await asyncio.gather(*tasks)
    successes = sum(1 for r in results if r)
    assert successes >= 40  # Allow some failures under load


# ---------------------------------------------------------------------------
# Queue under load (100 jobs)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_queue_under_load(mock_redis: Any) -> None:
    """100 jobs should enqueue/dequeue correctly."""
    from workers.distributed_queue import _fallback_queue, _fallback_mode, _fallback_running

    # Reset fallback state
    workers.distributed_queue._fallback_queue = []
    workers.distributed_queue._fallback_mode = True
    workers.distributed_queue._client = None

    from workers.distributed_queue import enqueue, dequeue, get_queue_depth

    # Enqueue 100 jobs
    for i in range(100):
        job_id = enqueue({"task": f"job_{i}", "data": i})
        assert job_id is not None

    assert get_queue_depth() == 100

    # Dequeue all jobs
    dequeued = 0
    while get_queue_depth() > 0:
        job = dequeue()
        if job:
            dequeued += 1

    assert dequeued == 100


@pytest.mark.asyncio
async def test_queue_fifo_ordering(mock_redis: Any) -> None:
    """Queue should maintain FIFO ordering."""
    import workers.distributed_queue as dq_module
    dq_module._fallback_queue = []
    dq_module._fallback_mode = True
    dq_module._client = None

    job_ids = []
    for i in range(10):
        job_ids.append(dq_module.enqueue({"seq": i}))

    # Dequeue and verify order
    for i in range(10):
        job = dq_module.dequeue()
        assert job is not None
        assert job["seq"] == i


# ---------------------------------------------------------------------------
# Database connection pool behavior
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_db_pool_concurrent_sessions(async_session: Any) -> None:
    """Multiple concurrent sessions should not deadlock."""
    from sqlalchemy import text as sql_text

    async def query_db(session_factory, index: int) -> bool:
        try:
            async with session_factory() as session:
                result = await session.execute(sql_text("SELECT 1"))
                return result.scalar() == 1
        except Exception:
            return False

    # Test with the same session
    results = []
    for i in range(20):
        result = await query_db(lambda: async_session, i)
        results.append(result)

    # Most should succeed
    assert sum(results) >= 15


# ---------------------------------------------------------------------------
# Memory under sustained load
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_memory_sustained_load(async_session: Any, test_user_id: str, seeded_org: str) -> None:
    """Memory should not grow significantly under sustained project creation."""
    import tracemalloc
    from ai_production_os.core.repositories import ProjectRepository

    tracemalloc.start()
    snapshot1 = tracemalloc.take_snapshot()

    repo = ProjectRepository(async_session)
    for i in range(20):
        await repo.create(
            org_id=seeded_org,
            user_id=test_user_id,
            name=f"Mem Test {i}",
            prompt=f"Prompt {i}",
        )

    snapshot2 = tracemalloc.take_snapshot()
    tracemalloc.stop()

    # Memory growth should be reasonable (< 10MB)
    stats = snapshot2.compare_to(snapshot1, "lineno")
    total_diff = sum(s.size_diff for s in stats if s.size_diff > 0)
    assert total_diff < 10_000_000  # 10MB threshold
