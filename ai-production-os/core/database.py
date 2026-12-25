"""
Database connection management for AI Production OS.

Async engine with connection pooling, session management, and health checks.
All configuration is read from environment variables.
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool
from sqlalchemy import text


# ---------------------------------------------------------------------------
# Configuration from environment variables
# ---------------------------------------------------------------------------
DB_HOST: str = os.getenv("DB_HOST", "localhost")
DB_PORT: int = int(os.getenv("DB_PORT", "5432"))
DB_NAME: str = os.getenv("DB_NAME", "ai_os")
DB_USER: str = os.getenv("DB_USER", "postgres")
DB_PASSWORD: str = os.getenv("DB_PASSWORD", "postgres")

# Connection pool settings
POOL_MIN_SIZE: int = int(os.getenv("DB_POOL_MIN", "5"))
POOL_MAX_SIZE: int = int(os.getenv("DB_POOL_MAX", "20"))
POOL_TIMEOUT: int = int(os.getenv("DB_POOL_TIMEOUT", "30"))
POOL_RECYCLE: int = int(os.getenv("DB_POOL_RECYCLE", "1800"))
POOL_PRE_PING: bool = os.getenv("DB_POOL_PRE_PING", "true").lower() == "true"

# ---------------------------------------------------------------------------
# Connection URL
# ---------------------------------------------------------------------------

def _build_database_url() -> str:
    """Build async PostgreSQL connection URL from env vars."""
    return (
        f"postgresql+asyncpg://"
        f"{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
    )


DATABASE_URL: str = _build_database_url()

# ---------------------------------------------------------------------------
# Engine and session factory
# ---------------------------------------------------------------------------

_engine: AsyncEngine | None = None
_async_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    """Return the singleton async engine, creating it if needed."""
    global _engine
    if _engine is None:
        _engine = create_async_engine(
            DATABASE_URL,
            pool_size=POOL_MIN_SIZE,
            max_overflow=POOL_MAX_SIZE - POOL_MIN_SIZE,
            pool_timeout=POOL_TIMEOUT,
            pool_recycle=POOL_RECYCLE,
            pool_pre_ping=POOL_PRE_PING,
            echo=os.getenv("DB_ECHO", "false").lower() == "true",
        )
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the singleton async session factory, creating it if needed."""
    global _async_session_factory
    if _async_session_factory is None:
        _async_session_factory = async_sessionmaker(
            bind=get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
        )
    return _async_session_factory


# ---------------------------------------------------------------------------
# Session dependency for FastAPI
# ---------------------------------------------------------------------------

async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency: yields an async session and ensures it is closed.

    Usage in route:
        @app.get("/items")
        async def list_items(session: AsyncSession = Depends(get_db_session)):
            ...
    """
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


@asynccontextmanager
async def get_session_context() -> AsyncGenerator[AsyncSession, None]:
    """
    Context manager for use outside of FastAPI (scripts, workers, etc).

    Usage:
        async with get_session_context() as session:
            result = await session.execute(select(User))
    """
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------

async def health_check() -> dict:
    """
    Verify database connectivity.

    Returns a dict with status details.
    Raises on failure.
    """
    try:
        async with get_engine().connect() as conn:
            result = await conn.execute(text("SELECT 1"))
            scalar = result.scalar()
            if scalar != 1:
                raise RuntimeError("Unexpected response from health check query")
        return {
            "status": "healthy",
            "database": DB_NAME,
            "host": DB_HOST,
            "pool_min": POOL_MIN_SIZE,
            "pool_max": POOL_MAX_SIZE,
        }
    except Exception as exc:
        return {
            "status": "unhealthy",
            "database": DB_NAME,
            "host": DB_HOST,
            "error": str(exc),
        }


async def close_engine() -> None:
    """Dispose of the engine and close all connections."""
    global _engine, _async_session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _async_session_factory = None


# ---------------------------------------------------------------------------
# RLS helper: set the current org context for the session
# ---------------------------------------------------------------------------

async def set_org_context(session: AsyncSession, org_id: str) -> None:
    """
    Set the application-level org_id for Row Level Security.

    RLS policies use current_setting('app.current_org_id') to filter rows.
    This function sets that value for the current session.
    """
    await session.execute(text(f"SELECT set_config('app.current_org_id', :org_id, false)"), {"org_id": org_id})
