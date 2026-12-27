"""
Confirming that customers own their email address, with a code they type in.

A code rather than a link: a link opened by the address's owner would also
confirm an account that somebody else created with their address.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from typing import Tuple

from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from auth.settings import SECRET_KEY
from core import mailer
from core.config_store import setting

MAX_ATTEMPTS = 5  # wrong guesses per code
MAX_CODES_PER_DAY = 10


def _hash(user_id: str, code: str) -> str:
    # Keyed, because six digits are quickly guessed from a plain hash
    return hmac.new(SECRET_KEY.encode(), f"email-code:{user_id}:{code}".encode(), hashlib.sha256).hexdigest()


async def _account(session: AsyncSession, user_id: str) -> Tuple[str, bool]:
    """The user's email address, and whether it still has to be confirmed."""
    row = (
        await session.execute(
            text("SELECT email, email_verified_at IS NULL AND role <> 'platform_admin' FROM users WHERE id = :uid"),
            {"uid": uuid.UUID(user_id)},
        )
    ).one()
    # Without a way to send email nobody could confirm anything
    needed = row[1] and setting("confirm_email") and await mailer.is_configured(session)
    return row[0], bool(needed)


async def is_needed(session: AsyncSession, user_id: str) -> bool:
    return (await _account(session, user_id))[1]


async def require(session: AsyncSession, user_id: str) -> None:
    """Stop unless the user's address is confirmed."""
    if await is_needed(session, user_id):
        raise HTTPException(status_code=403, detail="Please confirm your email address first")


async def send_code(session: AsyncSession, background: BackgroundTasks, user_id: str) -> None:
    """Email a new code, which replaces earlier ones. Commits."""
    email, needed = await _account(session, user_id)
    if not needed:
        return
    uid = uuid.UUID(user_id)
    await session.execute(text("SELECT 1 FROM users WHERE id = :uid FOR UPDATE"), {"uid": uid})  # one at a time
    today, just_now = (
        await session.execute(
            text(
                "SELECT COUNT(*), COALESCE(BOOL_OR(created_at > NOW() - INTERVAL '1 minute'), FALSE) "
                "FROM email_codes WHERE user_id = :uid AND created_at > NOW() - INTERVAL '1 day'"
            ),
            {"uid": uid},
        )
    ).one()
    if just_now:
        raise HTTPException(status_code=429, detail="We have just sent a code. Please wait a minute before asking for another")
    if today >= MAX_CODES_PER_DAY:
        raise HTTPException(status_code=429, detail="Too many codes were sent today. Please try again tomorrow")
    code = f"{secrets.randbelow(1_000_000):06d}"
    await session.execute(
        text(
            "INSERT INTO email_codes (user_id, code_hash, expires_at) "
            "VALUES (:uid, :hash, NOW() + INTERVAL '1 hour')"
        ),
        {"uid": uid, "hash": _hash(user_id, code)},
    )
    await session.commit()
    name = setting("site_name")
    background.add_task(
        mailer.send, email, f"{code} is your {name} code",
        f"To confirm your email address, enter this code on {name}:\n\n{code}\n\n"
        "It works for one hour. Don't give it to anyone.\n\n"
        "If you didn't create an account, ignore this email.\n",
    )


async def confirm(session: AsyncSession, user_id: str, code: str) -> None:
    """Check a code against the newest one sent. Commits."""
    if not await is_needed(session, user_id):
        return
    uid = uuid.UUID(user_id)
    expected = (
        await session.execute(
            text(
                "UPDATE email_codes SET attempts = attempts + 1 "
                "WHERE id = (SELECT id FROM email_codes WHERE user_id = :uid ORDER BY created_at DESC LIMIT 1) "
                "AND attempts < :max AND expires_at > NOW() RETURNING code_hash"
            ),
            {"uid": uid, "max": MAX_ATTEMPTS},
        )
    ).scalar()
    await session.commit()  # the attempt counts even if what follows fails
    if expected is None:
        raise HTTPException(status_code=400, detail="This code is no longer valid. Please ask for a new one")
    if not hmac.compare_digest(expected, _hash(user_id, "".join(code.split()))):
        raise HTTPException(status_code=400, detail="That code is not correct")
    await session.execute(text("UPDATE users SET email_verified_at = NOW() WHERE id = :uid"), {"uid": uid})
    await session.execute(text("DELETE FROM email_codes WHERE user_id = :uid"), {"uid": uid})
    await session.commit()
