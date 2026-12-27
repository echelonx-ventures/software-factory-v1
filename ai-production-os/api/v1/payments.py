"""Webhooks from payment providers. Public, because each one proves itself with a signature."""

from __future__ import annotations

import uuid
from typing import Any, Dict

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from core.config_store import load_providers
from core.database import get_db_session
from core.subscriptions import handle_webhook
from platform_config.payments import PaymentError

logger = structlog.get_logger("payments")

router = APIRouter(prefix="/payments", tags=["v1-payments"])


@router.post("/webhook/{provider_id}")
async def webhook(
    provider_id: uuid.UUID, request: Request, session: AsyncSession = Depends(get_db_session)
) -> Dict[str, Any]:
    providers = await load_providers(session, "payment", enabled_only=False)
    provider = next((p for p in providers if p.id == str(provider_id)), None)
    if provider is None:
        raise HTTPException(status_code=404, detail="Not found")
    try:
        await handle_webhook(session, provider, request.headers, await request.body())
    except (PaymentError, ValueError, KeyError, AttributeError) as exc:
        await session.rollback()
        logger.warning("webhook_rejected", provider=provider.name, error=str(exc))
        raise HTTPException(status_code=400, detail="Webhook not accepted") from exc
    return {"ok": True}
