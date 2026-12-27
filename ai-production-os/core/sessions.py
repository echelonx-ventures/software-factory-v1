"""
Session management with Redis (active sessions) + PostgreSQL (audit trail).

Tracks device, IP, user agent, and last-active timestamps.
Supports per-user session limits and bulk revocation.

Environment variables:
    REDIS_HOST, REDIS_PORT, REDIS_PASSWORD
    MAX_SESSIONS_PER_USER - Maximum concurrent sessions (default: 5)

Dependencies:
    pip install redis
"""

from __future__ import annotations

import hashlib
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from core.auth_core import REFRESH_TOKEN_EXPIRE_DAYS
from core.models import Session

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
REDIS_HOST: str = os.environ.get("REDIS_HOST", "localhost")
REDIS_PORT: int = int(os.environ.get("REDIS_PORT", "6379"))
REDIS_PASSWORD: Optional[str] = os.environ.get("REDIS_PASSWORD")
MAX_SESSIONS_PER_USER: int = int(os.environ.get("MAX_SESSIONS_PER_USER", "5"))

REDIS_KEY_PREFIX = "session:"


# ---------------------------------------------------------------------------
# Redis helper (lazy init)
# ---------------------------------------------------------------------------

_redis_client: Any = None


def _get_redis():
    """Get or create the Redis client singleton."""
    global _redis_client
    if _redis_client is None:
        import redis as redis_lib
        _redis_client = redis_lib.Redis(
            host=REDIS_HOST,
            port=REDIS_PORT,
            password=REDIS_PASSWORD if REDIS_PASSWORD else None,
            decode_responses=True,
            socket_connect_timeout=5,
        )
    return _redis_client


# ---------------------------------------------------------------------------
# Session CRUD
# ---------------------------------------------------------------------------

async def create_session(
    db: AsyncSession,
    user_id: str,
    device: Optional[str] = None,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
    token: Optional[str] = None,
    expires_at: Optional[datetime] = None,
) -> dict[str, Any]:
    """
    Record a new session in PostgreSQL and Redis.

    Enforces the per-user session limit. If the limit is exceeded, the oldest
    session is automatically revoked.

    Args:
        db: Async SQLAlchemy session.
        user_id: The user's UUID.
        device: Device identifier (e.g. "Chrome on macOS").
        ip_address: Client IP address.
        user_agent: Browser/user-agent string.
        token: Optional refresh token string to associate.
        expires_at: Optional session expiry timestamp.

    Returns:
        Dict with session details including the new session ``id``.
    """
    import uuid as uuid_mod

    session_id = str(uuid_mod.uuid4())
    now = datetime.now(timezone.utc)
    # Only a hash is stored: a leaked sessions table must not yield usable tokens
    session_token = hashlib.sha256((token or str(uuid_mod.uuid4())).encode()).hexdigest()
    expires = expires_at or now + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)

    # Check session count and enforce limit
    result = await db.execute(
        select(text("COUNT(*)"))
        .select_from(text("sessions"))
        .where(text("user_id = :uid AND expires_at > NOW()")),
        {"uid": user_id},
    )
    current_count = result.scalar() or 0

    if current_count >= MAX_SESSIONS_PER_USER:
        # Revoke oldest session
        await revoke_oldest_session(db, user_id)

    # Insert into PostgreSQL (audit trail)
    from sqlalchemy import insert

    await db.execute(
        insert(Session).values(
            id=session_id,
            user_id=user_id,
            token=session_token,
            expires_at=expires,
            device=device,
            ip_address=ip_address,
            user_agent=user_agent,
            last_active=now,
        )
    )

    # Store in Redis for fast lookups
    try:
        r = _get_redis()
        r.hset(
            f"{REDIS_KEY_PREFIX}{user_id}:{session_id}",
            mapping={
                "session_id": session_id,
                "user_id": user_id,
                "device": device or "",
                "ip_address": ip_address or "",
                "user_agent": user_agent or "",
                "created_at": now.isoformat(),
                "last_active": now.isoformat(),
            },
        )
        r.expire(f"{REDIS_KEY_PREFIX}{user_id}:{session_id}", 7 * 24 * 3600)
    except Exception:
        # Redis failure is non-fatal; PostgreSQL is the source of truth
        pass

    return {
        "id": session_id,
        "user_id": user_id,
        "device": device,
        "ip_address": ip_address,
        "user_agent": user_agent,
        "created_at": now.isoformat(),
        "last_active": now.isoformat(),
    }


async def list_user_sessions(db: AsyncSession, user_id: str) -> list[dict[str, Any]]:
    """
    List all active sessions for a user.

    Queries PostgreSQL as the authoritative source.

    Args:
        db: Async SQLAlchemy session.
        user_id: The user's UUID.

    Returns:
        List of session dicts sorted by last_active descending.
    """
    result = await db.execute(
        select(Session)
        .where(text("user_id = :uid AND expires_at > NOW()"))
        .order_by(text("last_active DESC")),
        {"uid": user_id},
    )
    rows = result.scalars().all()

    sessions = []
    for row in rows:
        sessions.append({
            "id": str(row.id),
            "device": row.device,
            "ip_address": row.ip_address,
            "user_agent": row.user_agent,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "last_active": row.last_active.isoformat() if row.last_active else None,
            "expires_at": row.expires_at.isoformat() if row.expires_at else None,
        })
    return sessions


async def revoke_session(db: AsyncSession, user_id: str, session_id: str) -> bool:
    """
    Revoke a specific session.

    Args:
        db: Async SQLAlchemy session.
        user_id: The user's UUID (for authorization).
        session_id: The session ID to revoke.

    Returns:
        True if the session was found and revoked, False otherwise.
    """
    from sqlalchemy import update

    result = await db.execute(
        update(Session)
        .where(
            Session.id == uuid.UUID(session_id),
            Session.user_id == uuid.UUID(user_id),
            Session.expires_at > datetime.now(timezone.utc),
        )
        .values(expires_at=datetime.now(timezone.utc))
        .returning(Session.id)
        .execution_options(synchronize_session=False)
    )
    revoked = result.scalar() is not None

    # Remove from Redis
    if revoked:
        try:
            r = _get_redis()
            r.delete(f"{REDIS_KEY_PREFIX}{user_id}:{session_id}")
        except Exception:
            pass

    return revoked


async def revoke_all_sessions(db: AsyncSession, user_id: str) -> int:
    """
    Revoke all sessions for a user (security logout).

    Args:
        db: Async SQLAlchemy session.
        user_id: The user's UUID.

    Returns:
        Number of sessions revoked.
    """
    from sqlalchemy import update

    now = datetime.now(timezone.utc)
    result = await db.execute(
        update(Session)
        .where(Session.user_id == uuid.UUID(user_id), Session.expires_at > now)
        .values(expires_at=now)
        .execution_options(synchronize_session=False)
    )
    count = result.rowcount or 0

    # Clear Redis cache for this user
    try:
        r = _get_redis()
        cursor = 0
        while True:
            cursor, keys = r.scan(cursor, match=f"{REDIS_KEY_PREFIX}{user_id}:*")
            if keys:
                r.delete(*keys)
            if cursor == 0:
                break
    except Exception:
        pass

    return count


async def revoke_oldest_session(db: AsyncSession, user_id: str) -> Optional[str]:
    """
    Revoke the oldest active session for a user.

    Used internally by create_session to enforce the session limit.
    """
    result = await db.execute(
        select(Session)
        .where(text("user_id = :uid AND expires_at > NOW()"))
        .order_by(text("created_at ASC"))
        .limit(1),
        {"uid": user_id},
    )
    oldest = result.scalar_one_or_none()
    if oldest:
        oldest.expires_at = datetime.now(timezone.utc)
        try:
            r = _get_redis()
            r.delete(f"{REDIS_KEY_PREFIX}{user_id}:{oldest.id}")
        except Exception:
            pass
        return str(oldest.id)
    return None


async def update_session_activity(db: AsyncSession, session_id: str) -> None:
    """
    Update the last_active timestamp for a session.

    Called on each authenticated request to track active sessions.
    """
    from sqlalchemy import update

    await db.execute(
        update(Session)
        .where(text("id = :sid"))
        .values(last_active=datetime.now(timezone.utc)),
        {"sid": session_id},
    )
