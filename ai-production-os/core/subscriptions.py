"""
Paid subscriptions: starting, following, replacing and ending them.

An organization's plan follows its subscription: it is granted when the provider
says the first payment arrived, and taken away when the subscription ends.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

import structlog
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core import email_confirmation, invoicing, payment_emails
from core.config_store import Provider, get_plan, load_providers, plans, setting
from core.database import get_engine, get_session_context
from platform_config import payments
from platform_config.payments import MANUAL, PaymentError, State

logger = structlog.get_logger("subscriptions")

RECONCILE_SECONDS = 300
LIVE = ("active", "past_due")
_COLUMNS = (
    "id, org_id, provider_id, plan, amount, currency, status, checkout_id, external_id, checkout_url, "
    "period_end, cancel_at_period_end, superseded, created_by, created_at, synced_at, tax"
)


async def _find(session: AsyncSession, where: str, **params: Any) -> List[Any]:
    result = await session.execute(text(f"SELECT {_COLUMNS} FROM subscriptions WHERE {where}"), params)
    return list(result.fetchall())


async def get(session: AsyncSession, subscription_id: uuid.UUID) -> Any:
    rows = await _find(session, "id = :id", id=subscription_id)
    if not rows:
        raise HTTPException(status_code=404, detail="Subscription not found")
    return rows[0]


async def _provider(session: AsyncSession, provider_id: Any) -> Provider:
    found = await load_providers(session, "payment", enabled_only=False)
    return next(p for p in found if p.id == str(provider_id))


def _client(provider: Provider):
    return payments.create_client(provider.type, provider.config, provider.secrets)


def reference(subscription_id: Any) -> str:
    """Short code customers quote with a manual payment."""
    return str(subscription_id).split("-")[0].upper()


# -- Starting -----------------------------------------------------------------


async def start(session: AsyncSession, user_id: str, org_id: str, plan_code: str, provider_id: str) -> Any:
    """Begin paying for a plan. Returns the pending subscription."""
    await email_confirmation.require(session, user_id)
    plan = next((p for p in plans() if p.code == plan_code and p.is_public and p.price_monthly > 0), None)
    if plan is None:
        raise HTTPException(status_code=400, detail="This plan cannot be bought")
    provider = next((p for p in await load_providers(session, "payment") if p.id == provider_id), None)
    if provider is None:
        raise HTTPException(status_code=400, detail="This way to pay is no longer available")
    if provider.type != MANUAL and not setting("public_url"):
        logger.error("checkout_failed", error="The address of this website is not set")
        raise HTTPException(status_code=503, detail="Payments are not available right now")

    oid = uuid.UUID(org_id)
    await session.execute(text("SELECT 1 FROM organizations WHERE id = :oid FOR UPDATE"), {"oid": oid})
    tax = await invoicing.quote(session, oid, plan)
    amount = Decimal(tax["total"]) if tax else Decimal(str(plan.price_monthly))
    open_ = await _find(session, "org_id = :oid AND status <> 'ended' ORDER BY created_at DESC", oid=oid)
    for sub in open_:
        if sub.status in LIVE and sub.plan == plan.code and not sub.superseded and not sub.cancel_at_period_end:
            raise HTTPException(status_code=409, detail="You already pay for this plan")
        if (
            sub.status == "pending" and sub.plan == plan.code and str(sub.provider_id) == provider.id
            and sub.amount == amount and sub.tax == tax and sub.currency == plan.currency
            and sub.created_at > datetime.now(timezone.utc) - timedelta(hours=12)
        ):
            await session.commit()
            return sub  # continue the checkout that is already open

    email = (
        await session.execute(text("SELECT email FROM users WHERE id = :uid"), {"uid": uuid.UUID(user_id)})
    ).scalar_one()
    sub_id = uuid.uuid4()
    await session.execute(
        text(
            "INSERT INTO subscriptions (id, org_id, provider_id, plan, amount, currency, created_by, tax) "
            "VALUES (:id, :oid, :pid, :plan, :amount, :currency, :uid, :tax)"
        ),
        {
            "id": sub_id, "oid": oid, "pid": uuid.UUID(provider.id), "plan": plan.code,
            "amount": amount, "currency": plan.currency, "uid": uuid.UUID(user_id),
            "tax": json.dumps(tax) if tax else None,
        },
    )

    if provider.type == MANUAL:
        checkout = payments.Checkout(provider.config.get("payment_link"))
    else:
        try:
            checkout = await _client(provider).create_checkout(payments.Order(
                reference=str(sub_id), plan_name=f"{setting('site_name')} {plan.name}" + (" (including tax)" if tax and tax["taxes"] else ""),
                amount=amount,
                currency=plan.currency, email=email, return_url=f"{setting('public_url')}/billing",
            ))
        except PaymentError as exc:
            await session.rollback()
            logger.error("checkout_failed", provider=provider.name, error=str(exc))
            raise HTTPException(
                status_code=502, detail=f"{provider.name} could not start the payment. Please try again later."
            ) from exc
    await session.execute(
        text("UPDATE subscriptions SET checkout_id = :cid, external_id = :eid, checkout_url = :url WHERE id = :id"),
        {"cid": checkout.checkout_id, "eid": checkout.external_id, "url": checkout.url, "id": sub_id},
    )
    await session.commit()
    if provider.type == MANUAL:
        payment_emails.order_placed(sub_id, reference(sub_id))
    return await get(session, sub_id)


# -- Following ----------------------------------------------------------------


async def _apply(session: AsyncSession, subscription_id: Any, state: State) -> None:
    """Save what is known about a subscription and adjust the organization's plan. Commits."""
    org_id = (
        await session.execute(text("SELECT org_id FROM subscriptions WHERE id = :id"), {"id": subscription_id})
    ).scalar_one()
    # One change per organization at a time: webhooks, polling and customers overlap
    await session.execute(text("SELECT 1 FROM organizations WHERE id = :oid FOR UPDATE"), {"oid": org_id})
    before = await get(session, subscription_id)
    await session.execute(
        text(
            "UPDATE subscriptions SET status = :status, external_id = COALESCE(:eid, external_id), "
            "period_end = COALESCE(:period_end, period_end), "
            "cancel_at_period_end = COALESCE(:cancel, cancel_at_period_end), synced_at = NOW() WHERE id = :id"
        ),
        {"id": subscription_id, "status": state.status, "eid": state.external_id,
         "period_end": state.period_end, "cancel": state.cancel_at_period_end},
    )
    for p in state.payments:
        added = await session.execute(
            text(
                "INSERT INTO payments (subscription_id, external_id, amount, currency, paid_at, receipt_url) "
                "VALUES (:sid, :eid, :amount, :currency, :paid_at, :url) "
                "ON CONFLICT (subscription_id, external_id) DO NOTHING RETURNING id"
            ),
            {"sid": subscription_id, "eid": p.external_id, "amount": p.amount, "currency": p.currency,
             "paid_at": p.paid_at, "url": p.receipt_url},
        )
        payment_id = added.scalar()
        if payment_id:
            await invoicing.issue(session, before, payment_id, p)

    was_live, is_live = before.status in LIVE, state.status in LIVE
    new_plan: Optional[str] = None
    if is_live and not was_live:
        new_plan = before.plan
        # The newest payment wins; what it replaces is cancelled right after this
        await session.execute(
            text("UPDATE subscriptions SET superseded = (id <> :id) WHERE org_id = :oid AND status <> 'ended'"),
            {"id": subscription_id, "oid": org_id},
        )
    elif was_live and not is_live:
        others = await _find(session, "org_id = :oid AND status IN ('active', 'past_due') AND NOT superseded", oid=org_id)
        if not others:
            new_plan = get_plan(None).code
    if new_plan is not None:
        await session.execute(text("UPDATE organizations SET plan = :plan WHERE id = :oid"), {"plan": new_plan, "oid": org_id})
    if before.status != state.status:
        await session.execute(
            text(
                "INSERT INTO audit_logs (org_id, action, resource_type, resource_id, details) "
                "VALUES (:oid, :action, 'subscription', :id, :details)"
            ),
            {"oid": org_id, "action": f"subscription_{state.status}", "id": subscription_id,
             "details": json.dumps({"plan": before.plan, "from": before.status})},
        )
    unannounced: List[Any] = []
    if state.status != "pending":  # a payment can be visible shortly before the plan starts
        claimed = await session.execute(
            text("UPDATE payments SET announced = TRUE WHERE subscription_id = :id AND NOT announced RETURNING id"),
            {"id": subscription_id},
        )
        unannounced = list(claimed.scalars())
    await session.commit()
    payment_emails.payments_received(subscription_id, unannounced)
    await _cancel_superseded(session, org_id)


async def _cancel_superseded(session: AsyncSession, org_id: Any) -> None:
    for sub in await _find(session, "org_id = :oid AND superseded AND status <> 'ended'", oid=org_id):
        provider = await _provider(session, sub.provider_id)
        try:
            if provider.type != MANUAL:
                await _client(provider).cancel(sub.checkout_id, sub.external_id, now=True)
        except PaymentError as exc:
            # Tried again by the reconciler. It may also have ended by itself.
            logger.error("cancel_superseded_failed", subscription=str(sub.id), error=str(exc))
            continue
        await session.execute(text("UPDATE subscriptions SET status = 'ended' WHERE id = :id"), {"id": sub.id})
        await session.commit()


async def sync(session: AsyncSession, sub: Any) -> None:
    """Bring a subscription up to date with its provider. Raises PaymentError."""
    provider = await _provider(session, sub.provider_id)
    if provider.type != MANUAL:
        await _apply(session, sub.id, await _client(provider).fetch_state(sub.checkout_id, sub.external_id))
        return
    now = datetime.now(timezone.utc)
    status = sub.status
    if status == "pending":
        if sub.created_at < now - timedelta(days=14):
            status = "ended"
    elif sub.period_end < now:
        late = sub.cancel_at_period_end or sub.period_end + timedelta(days=setting("payment_grace_days")) < now
        status = "ended" if late else "past_due"
    if status != sub.status:
        await _apply(session, sub.id, State(status))


async def refresh(session: AsyncSession, sub: Any) -> None:
    """Sync on a customer's request, at most every few seconds."""
    if sub.status == "ended" or (sub.synced_at and sub.synced_at > datetime.now(timezone.utc) - timedelta(seconds=4)):
        return
    try:
        await sync(session, sub)
    except PaymentError as exc:
        await session.rollback()
        logger.error("subscription_sync_failed", subscription=str(sub.id), error=str(exc))
        raise HTTPException(status_code=502, detail="The payment provider is not answering. Please try again.") from exc


async def handle_webhook(session: AsyncSession, provider: Provider, headers: Any, body: bytes) -> None:
    """A webhook only says that something changed; the provider is then asked what."""
    if provider.type == MANUAL or not provider.secrets.get("webhook_secret"):
        raise PaymentError("This provider has no webhook")
    ids = _client(provider).read_webhook(headers, body)
    for sub in await _find(
        session, "provider_id = :pid AND (external_id = ANY(:ids) OR checkout_id = ANY(:ids))",
        pid=uuid.UUID(provider.id), ids=ids,
    ):
        await sync(session, sub)


# -- Changing -----------------------------------------------------------------


async def cancel(session: AsyncSession, sub: Any) -> None:
    """Stop paying. A paid plan stays until the end of the month that was paid for."""
    if sub.status == "ended":
        return
    provider = await _provider(session, sub.provider_id)
    pending = sub.status == "pending"
    if provider.type != MANUAL:
        try:
            await _client(provider).cancel(sub.checkout_id, sub.external_id, now=pending or sub.status == "past_due")
        except PaymentError as exc:
            await session.rollback()
            logger.error("cancel_failed", subscription=str(sub.id), error=str(exc))
            raise HTTPException(
                status_code=502, detail=f"{provider.name} could not cancel the subscription. Please try again."
            ) from exc
    if pending or sub.status == "past_due":
        await _apply(session, sub.id, State("ended"))
    else:
        await session.execute(
            text("UPDATE subscriptions SET cancel_at_period_end = TRUE WHERE id = :id"), {"id": sub.id}
        )
        await session.commit()


async def record_manual_payment(session: AsyncSession, sub: Any) -> None:
    """An administrator received a month's payment."""
    provider = await _provider(session, sub.provider_id)
    if provider.type != MANUAL or sub.status == "ended":
        raise HTTPException(status_code=409, detail="No payment can be recorded for this subscription")
    now = datetime.now(timezone.utc)
    next_end = (
        await session.execute(
            text("SELECT GREATEST(CAST(:now AS TIMESTAMPTZ), COALESCE(period_end, :now)) + INTERVAL '1 month' FROM subscriptions WHERE id = :id"),
            {"now": now, "id": sub.id},
        )
    ).scalar_one()
    payment = payments.Payment(f"manual-{uuid.uuid4()}", sub.amount, sub.currency, now, None)
    await _apply(session, sub.id, State("active", period_end=next_end, cancel_at_period_end=False, payments=[payment]))


async def view(session: AsyncSession, org_id: str) -> Dict[str, Any]:
    """What the billing page shows."""
    oid = uuid.UUID(org_id)
    providers = {p.id: p for p in await load_providers(session, "payment", enabled_only=False)}

    def show(sub: Any) -> Dict[str, Any]:
        provider = providers[str(sub.provider_id)]
        manual = provider.type == MANUAL
        return {
            "id": str(sub.id), "plan": sub.plan, "amount": float(sub.amount), "currency": sub.currency,
            "status": sub.status, "provider": provider.name, "checkout_url": sub.checkout_url,
            "period_end": sub.period_end.isoformat() if sub.period_end else None,
            "cancel_at_period_end": sub.cancel_at_period_end,
            "instructions": provider.config["instructions"] if manual else None,
            "reference": reference(sub.id) if manual else None,
        }

    open_ = await _find(session, "org_id = :oid AND status <> 'ended' AND NOT superseded ORDER BY created_at DESC", oid=oid)
    history = await session.execute(
        text(
            "SELECT p.amount, p.currency, p.paid_at, p.receipt_url, s.plan, i.id, i.number FROM payments p "
            "JOIN subscriptions s ON s.id = p.subscription_id LEFT JOIN invoices i ON i.payment_id = p.id WHERE s.org_id = :oid ORDER BY p.paid_at DESC LIMIT 100"
        ),
        {"oid": oid},
    )
    return {
        "current": next((show(s) for s in open_ if s.status in LIVE), None),
        "pending": next((show(s) for s in open_ if s.status == "pending"), None),
        "providers": [{"id": p.id, "name": p.name} for p in providers.values() if p.enabled],
        "payments": [
            {"amount": float(r[0]), "currency": r[1], "paid_at": r[2].isoformat(), "receipt_url": r[3], "plan": r[4],
             "invoice": {"id": str(r[5]), "number": r[6]} if r[5] else None}
            for r in history.fetchall()
        ],
        "tax": await invoicing.billing_view(session, oid),
    }


# -- Reconciling --------------------------------------------------------------


async def _reconcile_once() -> None:
    async with get_session_context() as session:
        due = await _find(
            session,
            "status <> 'ended' AND (status = 'pending' OR superseded OR period_end < NOW() "
            "OR synced_at < NOW() - INTERVAL '1 day') ORDER BY synced_at NULLS FIRST LIMIT 200",
        )
    for sub in due:
        try:
            async with get_session_context() as session:
                await sync(session, sub)
                await _cancel_superseded(session, sub.org_id)
        except Exception as exc:  # one broken subscription must not stop the others
            logger.error("reconcile_failed", subscription=str(sub.id), error=str(exc))


async def keep_reconciling() -> None:
    """Catch everything webhooks missed. Only one API process does this at a time."""
    while True:
        await asyncio.sleep(RECONCILE_SECONDS)
        try:
            async with get_engine().connect() as lock:
                if (await lock.execute(text("SELECT pg_try_advisory_lock(7302)"))).scalar():
                    try:
                        await _reconcile_once()
                    finally:
                        await lock.execute(text("SELECT pg_advisory_unlock(7302)"))
        except Exception as exc:
            logger.error("reconcile_error", error=str(exc))
