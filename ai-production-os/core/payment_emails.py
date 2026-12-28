"""
Emails about orders and payments.

Call these right after the commit that saved the order or payment. They return at
once, and nothing that goes wrong here reaches the caller. They don't use FastAPI's
background tasks, because those are dropped when the request fails after the commit,
and a payment is announced only once.
"""

from __future__ import annotations

import asyncio
from decimal import Decimal
from typing import Any, Coroutine, List, Set
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import text

from core import mailer
from core.config_store import plans, setting
from core.database import get_session_context
from platform_config.payments import decimals

logger = structlog.get_logger("payment_emails")

_running: Set[asyncio.Task] = set()  # asyncio itself doesn't keep tasks alive


def order_placed(subscription_id: Any, reference: str) -> None:
    """Tell the platform's administrators that a customer will pay outside the website."""
    if setting("email_manual_orders"):
        _start(_order_placed(subscription_id, reference))


def payments_received(subscription_id: Any, payment_ids: List[Any]) -> None:
    """Tell the customer that payments arrived. Pass each payment only once."""
    if payment_ids and setting("email_payments"):
        _start(_payments_received(subscription_id, payment_ids))


def _start(work: Coroutine[Any, Any, None]) -> None:
    task = asyncio.create_task(_logged(work))
    _running.add(task)
    task.add_done_callback(_running.discard)


async def _logged(work: Coroutine[Any, Any, None]) -> None:
    try:
        await work
    except Exception as exc:
        logger.error("payment_email_failed", error=str(exc))


def _money(amount: Decimal, currency: str) -> str:
    return f"{amount:.{decimals(currency)}f} {currency}"


def _plan_name(code: str) -> str:
    return next((p.name for p in plans() if p.code == code), code)


async def _order_placed(subscription_id: Any, reference: str) -> None:
    async with get_session_context() as session:
        if not await mailer.is_configured(session):
            return
        order = (
            await session.execute(
                text(
                    "SELECT o.name AS workspace, u.email, s.plan, s.amount, s.currency FROM subscriptions s "
                    "JOIN organizations o ON o.id = s.org_id LEFT JOIN users u ON u.id = s.created_by WHERE s.id = :id"
                ),
                {"id": subscription_id},
            )
        ).one()
        admins = (
            await session.execute(
                text("SELECT email FROM users WHERE role = 'platform_admin' AND status = 'active' ORDER BY created_at")
            )
        ).scalars().all()
    body = (
        "A customer ordered a plan and will pay outside the website.\n\n"
        # Customers choose the name, so it must not be able to add lines of its own
        f"Workspace: {' '.join(order.workspace.split())}\n"
        f"Customer: {order.email or 'unknown'}\n"
        f"Plan: {_plan_name(order.plan)}\n"
        f"Amount: {_money(order.amount, order.currency)} per month\n"
        f"Reference: {reference}\n\n"
        "The plan starts when you confirm the payment. Once the money has arrived, do that here:\n"
        f"{setting('public_url')}/admin/payments\n"
    )
    for address in admins:
        await mailer.send(address, f"New order {reference}, waiting for payment", body)


async def _payments_received(subscription_id: Any, payment_ids: List[Any]) -> None:
    async with get_session_context() as session:
        if not await mailer.is_configured(session):
            return
        # The buyer, or the workspace's owner if the buyer no longer manages it
        sub = (
            await session.execute(
                text(
                    "SELECT s.plan, s.status, s.superseded, s.period_end, COALESCE("
                    "(SELECT u.email FROM org_members m JOIN users u ON u.id = m.user_id WHERE m.org_id = s.org_id "
                    "AND m.user_id = s.created_by AND m.role IN ('owner', 'admin') AND u.status = 'active'), "
                    "(SELECT u.email FROM organizations o JOIN users u ON u.id = o.owner_id "
                    "WHERE o.id = s.org_id AND u.status = 'active')) AS email FROM subscriptions s WHERE s.id = :id"
                ),
                {"id": subscription_id},
            )
        ).one()
        payments = (
            await session.execute(
                text(
                    "SELECT p.amount, p.currency, i.id AS invoice_id, i.number FROM payments p "
                    "LEFT JOIN invoices i ON i.payment_id = p.id WHERE p.id = ANY(:ids) ORDER BY p.paid_at, i.number"
                ),
                {"ids": payment_ids},
            )
        ).fetchall()
    if sub.email is None:
        return
    url, plan = setting("public_url"), _plan_name(sub.plan)
    lines = ["Thank you, we received your payment.", ""]
    for p in payments:
        lines.append(f"{plan} plan: {_money(p.amount, p.currency)}")
        if p.invoice_id:
            lines.append(f"Invoice {p.number}: {url}/invoices/{p.invoice_id}")
    subject = f"Payment received for your {plan} plan"
    # Not true for a payment that was only noticed after the subscription ended or was replaced
    if sub.status == "active" and not sub.superseded and sub.period_end:
        until = sub.period_end.astimezone(ZoneInfo(setting("business_timezone")))
        day = f"{until.day} {until:%B %Y}"
        lines += ["", f"Your {plan} plan is active until {day}."]
        subject = f"Payment received: your {plan} plan is active until {day}"
    lines += ["", f"See your plan and payments: {url}/billing", ""]
    await mailer.send(sub.email, subject, "\n".join(lines))
