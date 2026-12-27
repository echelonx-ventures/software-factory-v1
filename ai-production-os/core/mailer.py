"""Email to customers, through the providers configured in the admin panel."""

from __future__ import annotations

import asyncio

import structlog

from core.config_store import load_providers, setting
from core.database import get_session_context
from platform_config import mail

logger = structlog.get_logger("mailer")


async def is_configured(session) -> bool:
    return bool(setting("public_url") and await load_providers(session, "email"))


async def send(to: str, subject: str, body: str) -> None:
    """Send a plain-text email. Failures are logged, not raised (runs in the background)."""
    async with get_session_context() as session:
        providers = await load_providers(session, "email")
    for provider in providers:
        try:
            await asyncio.to_thread(
                mail.send, provider.config, provider.secrets,
                sender_name=setting("site_name"), to=to, subject=subject, body=body,
            )
            return
        except mail.MailError as exc:
            logger.error("email_failed", provider=provider.name, subject=subject, error=str(exc))
