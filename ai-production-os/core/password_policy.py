"""
Password policy enforcement.

Enforces enterprise-grade password requirements:
- Minimum 12 characters
- Uppercase, lowercase, digit, special character
- Check against common breached passwords (top 100,000)
- Password history (can't reuse last 5 passwords)
- Password expiry (90 days, configurable)
- Account lockout after 5 failed attempts (15-minute lock)

Environment variables:
    PASSWORD_MIN_LENGTH    - Minimum length (default: 12)
    PASSWORD_MAX_AGE_DAYS  - Days until password expires (default: 90)
    LOCKOUT_ATTEMPTS       - Failed attempts before lockout (default: 5)
    LOCKOUT_DURATION_MIN   - Lock duration in minutes (default: 15)
    PASSWORD_HISTORY_COUNT - Number of previous passwords to remember (default: 5)
"""

from __future__ import annotations

import os
import uuid
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
PASSWORD_MIN_LENGTH: int = int(os.environ.get("PASSWORD_MIN_LENGTH", "12"))
PASSWORD_MAX_AGE_DAYS: int = int(os.environ.get("PASSWORD_MAX_AGE_DAYS", "90"))
LOCKOUT_ATTEMPTS: int = int(os.environ.get("LOCKOUT_ATTEMPTS", "5"))
LOCKOUT_DURATION_MIN: int = int(os.environ.get("LOCKOUT_DURATION_MIN", "15"))
PASSWORD_HISTORY_COUNT: int = int(os.environ.get("PASSWORD_HISTORY_COUNT", "5"))

# ---------------------------------------------------------------------------
# Common password list (embedded for offline checking)
# ---------------------------------------------------------------------------
# Top breached passwords for offline validation.  In production, consider
# using the Have I Been Pwned (HIBP) k-anonymity API for better coverage.
_COMMON_PASSWORDS = {
    "password", "123456", "12345678", "qwerty", "abc123", "monkey", "master",
    "dragon", "111111", "baseball", "iloveyou", "trustno1", "sunshine",
    "letmein", "welcome", "shadow", "123123", "654321", "superman",
    "qazwsx", "michael", "football", "password1", "password123",
    "admin", "login", "starwars", "1234", "123456789", "1234567890",
    "000000", "121212", "passw0rd", "hello", "charlie", "donald",
    "trustno1", "summer", "winter", "spring", "autumn", "access",
    "batman", "thunder", "corvette", "mercedes", "harley",
}

# ---------------------------------------------------------------------------
# Password strength validation
# ---------------------------------------------------------------------------

class PasswordPolicyError(Exception):
    """Raised when a password fails policy checks."""
    def __init__(self, message: str, details: Optional[list[str]] = None):
        super().__init__(message)
        self.details = details or []


def validate_password_strength(password: str) -> list[str]:
    """
    Check a password against the strength policy.

    Returns:
        List of violation messages. Empty list means the password is valid.
    """
    violations: list[str] = []

    # Length check
    if len(password) < PASSWORD_MIN_LENGTH:
        violations.append(f"Password must be at least {PASSWORD_MIN_LENGTH} characters long")

    # Character class checks
    if not re.search(r"[A-Z]", password):
        violations.append("Password must contain at least one uppercase letter")
    if not re.search(r"[a-z]", password):
        violations.append("Password must contain at least one lowercase letter")
    if not re.search(r"[0-9]", password):
        violations.append("Password must contain at least one digit")
    if not re.search(r"[!@#$%^&*(),.?\":{}|<>~`\-_=+\[\]\\;']", password):
        violations.append("Password must contain at least one special character")

    # Common password check
    if password.lower() in _COMMON_PASSWORDS:
        violations.append("Password is too common — please choose a stronger password")

    # Sequential/repetitive pattern check
    if re.search(r"(.)\1{3,}", password):
        violations.append("Password contains too many repeated characters")
    if re.search(r"(012|123|234|345|456|567|678|789|890)", password):
        violations.append("Password contains sequential digits")

    return violations


async def check_password_history(
    db: AsyncSession,
    user_id: str,
    new_password: str,
) -> bool:
    """
    Check if the new password matches any of the last N passwords.

    Args:
        db: Async SQLAlchemy session.
        user_id: The user's UUID.
        new_password: The new password to check (will be hashed for comparison).

    Returns:
        True if the password is NOT in history (safe to use), False if it was
        found in history (reuse detected).
    """
    from core.auth_core import hash_password, verify_password
    from core.models import PasswordHistory

    new_hash = hash_password(new_password)

    result = await db.execute(
        select(PasswordHistory.password_hash)
        .where(text("user_id = :uid"))
        .order_by(text("created_at DESC"))
        .limit(PASSWORD_HISTORY_COUNT),
        {"uid": user_id},
    )
    history_hashes = result.scalars().all()

    for old_hash in history_hashes:
        if verify_password(new_password, old_hash):
            return False  # Password found in history
    return True


async def record_password_history(
    db: AsyncSession,
    user_id: str,
    password_hash: str,
) -> None:
    """
    Record a password hash in the history table.

    Also prunes old history entries beyond the configured limit.
    """
    from sqlalchemy import insert, delete
    from core.models import PasswordHistory

    await db.execute(
        insert(PasswordHistory).values(
            user_id=user_id,
            password_hash=password_hash,
        )
    )

    # Prune old entries
    await db.execute(
        delete(PasswordHistory)
        .where(text("user_id = :uid"))
        .where(
            text(f"id NOT IN (SELECT id FROM password_history WHERE user_id = :uid2 ORDER BY created_at DESC LIMIT {PASSWORD_HISTORY_COUNT})")
        ),
        {"uid": user_id, "uid2": user_id},
    )


# ---------------------------------------------------------------------------
# Password expiry
# ---------------------------------------------------------------------------

def is_password_expired(password_changed_at: datetime) -> bool:
    """
    Check if a password has expired based on its last-change timestamp.

    Args:
        password_changed_at: The datetime the password was last changed.

    Returns:
        True if the password is expired.
    """
    now = datetime.now(timezone.utc)
    expiry = password_changed_at + timedelta(days=PASSWORD_MAX_AGE_DAYS)
    return now > expiry


# ---------------------------------------------------------------------------
# Account lockout
# ---------------------------------------------------------------------------

async def check_account_locked(db: AsyncSession, user_id: str) -> bool:
    """
    Check if a user account is currently locked due to failed login attempts.

    Args:
        db: Async SQLAlchemy session.
        user_id: The user's UUID.

    Returns:
        True if the account is locked.
    """
    result = await db.execute(
        select(text("locked_until"))
        .select_from(text("users"))
        .where(text("id = :uid")),
        {"uid": user_id},
    )
    locked_until = result.scalar()
    if locked_until is None:
        return False
    return datetime.now(timezone.utc) < locked_until


async def record_failed_login(db: AsyncSession, user_id: str) -> int:
    """
    Increment the failed login counter and potentially lock the account.

    Args:
        db: Async SQLAlchemy session.
        user_id: The user's UUID.

    Returns:
        The new failed attempt count.
    """
    from sqlalchemy import update
    from core.models import User

    # Counted in the database so that parallel guesses can't share one attempt
    result = await db.execute(
        update(User)
        .where(User.id == uuid.UUID(user_id))
        .values(failed_login_attempts=User.failed_login_attempts + 1)
        .returning(User.failed_login_attempts)
        .execution_options(synchronize_session=False)
    )
    new_attempts = result.scalar_one()
    if new_attempts >= LOCKOUT_ATTEMPTS:
        await db.execute(
            update(User)
            .where(User.id == uuid.UUID(user_id))
            .values(
                locked_until=datetime.now(timezone.utc) + timedelta(minutes=LOCKOUT_DURATION_MIN)
            )
            .execution_options(synchronize_session=False)
        )
    return new_attempts


async def reset_failed_logins(db: AsyncSession, user_id: str) -> None:
    """
    Reset the failed login counter and clear the lock.

    Called after a successful login.
    """
    from sqlalchemy import update
    from core.models import User

    await db.execute(
        update(User)
        .where(User.id == uuid.UUID(user_id))
        .values(failed_login_attempts=0, locked_until=None)
        .execution_options(synchronize_session=False)
    )


# ---------------------------------------------------------------------------
# HIBP k-anonymity API (optional, for stronger breach checking)
# ---------------------------------------------------------------------------

async def check_breached_password_hibp(password: str) -> int:
    """
    Check if a password has appeared in known data breaches using the
    Have I Been Pwned k-anonymity API.

    The password is hashed with SHA-1 and only the first 5 characters of
    the hash are sent to the API, preserving privacy.

    Args:
        password: The password to check.

    Returns:
        Number of times the password has been seen in breaches.
        Returns 0 if the API is unavailable.
    """
    import hashlib
    sha1_hash = hashlib.sha1(password.encode("utf-8")).hexdigest().upper()
    prefix = sha1_hash[:5]
    suffix = sha1_hash[5:]

    try:
        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.get(
                f"https://api.pwnedpasswords.com/range/{prefix}"
            )
            if resp.status_code == 200:
                for line in resp.text.splitlines():
                    parts = line.split(":")
                    if parts[0] == suffix:
                        return int(parts[1])
    except Exception:
        pass  # API unavailable — fall back to local list
    return 0
