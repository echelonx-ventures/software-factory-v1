"""
Monthly subscriptions through a payment provider.

The provider hosts the payment page, so card details never reach this server.
``fetch_state`` is the only source of truth about whether someone has paid.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Mapping, Optional

import httpx

MANUAL = "manual"  # confirmed by an administrator; has no API

# Currencies whose smallest unit is not 1/100. ISK and UGX have no smaller unit
# either, but Stripe wants them sent as if they had two decimals.
_ZERO_DECIMAL = {"BIF", "CLP", "DJF", "GNF", "JPY", "KMF", "KRW", "MGA", "PYG", "RWF", "VND", "VUV", "XAF", "XOF", "XPF"}
_THREE_DECIMAL = {"BHD", "JOD", "KWD", "OMR", "TND"}


class PaymentError(Exception):
    """The provider refused a request or could not be reached."""


@dataclass
class Order:
    reference: str
    plan_name: str
    amount: Decimal
    currency: str
    email: str
    return_url: str


@dataclass
class Checkout:
    url: Optional[str]
    checkout_id: Optional[str] = None
    external_id: Optional[str] = None


@dataclass
class Payment:
    external_id: str
    amount: Decimal
    currency: str
    paid_at: datetime
    receipt_url: Optional[str]


@dataclass
class State:
    status: str  # pending, active, past_due or ended
    external_id: Optional[str] = None
    period_end: Optional[datetime] = None
    cancel_at_period_end: Optional[bool] = None  # None: the provider doesn't say
    payments: List[Payment] = field(default_factory=list)


def decimals(currency: str) -> int:
    """Decimal places of the prices we charge; three-decimal currencies are charged in steps of 0.01."""
    return 0 if currency in _ZERO_DECIMAL or currency in ("ISK", "UGX") else 2


def _unit(currency: str) -> int:
    return 1 if currency in _ZERO_DECIMAL else 1000 if currency in _THREE_DECIMAL else 100


def to_minor(amount: Decimal, currency: str) -> int:
    minor = amount * _unit(currency)
    if minor != minor.to_integral_value():
        raise PaymentError(f"{amount} is not a valid amount in {currency}")
    return int(minor)


def from_minor(amount: int, currency: str) -> Decimal:
    return Decimal(amount) / _unit(currency)


def _time(seconds: Optional[int]) -> Optional[datetime]:
    return datetime.fromtimestamp(seconds, timezone.utc) if seconds else None


async def _request(method: str, url: str, **kwargs: Any) -> Dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.request(method, url, **kwargs)
        data = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise PaymentError(f"No usable reply from the payment provider: {exc}") from exc
    if response.status_code >= 400:
        error = data.get("error") if isinstance(data, dict) else None
        detail = (error.get("message") or error.get("description")) if isinstance(error, dict) else error
        raise PaymentError(f"The payment provider answered {response.status_code}: {detail}")
    return data


class Stripe:
    STATUS = {
        "trialing": "active", "active": "active", "past_due": "past_due", "incomplete": "pending",
        # unpaid and paused: retries are over or collection stopped, so the service is no longer paid for
        "unpaid": "ended", "paused": "ended", "canceled": "ended", "incomplete_expired": "ended",
    }

    def __init__(self, config: Dict[str, Any], secrets: Dict[str, str]) -> None:
        self.config, self.secrets = config, secrets

    async def _call(self, method: str, path: str, data: Any = None, key: Optional[str] = None) -> Dict[str, Any]:
        headers = {
            "Authorization": f"Bearer {self.secrets['secret_key']}", "Stripe-Version": self.config["api_version"],
        }
        if key:
            headers["Idempotency-Key"] = key
        return await _request(method, f"{self.config['base_url']}/v1/{path}", headers=headers, data=data)

    async def create_checkout(self, order: Order) -> Checkout:
        session = await self._call("POST", "checkout/sessions", {
            "mode": "subscription",
            "line_items[0][quantity]": "1",
            "line_items[0][price_data][currency]": order.currency.lower(),
            "line_items[0][price_data][unit_amount]": str(to_minor(order.amount, order.currency)),
            "line_items[0][price_data][recurring][interval]": "month",
            "line_items[0][price_data][product_data][name]": order.plan_name,
            "client_reference_id": order.reference,
            "subscription_data[metadata][reference]": order.reference,
            "customer_email": order.email,
            "success_url": order.return_url,
            "cancel_url": order.return_url,
        }, key=order.reference)
        return Checkout(session["url"], checkout_id=session["id"])

    async def fetch_state(self, checkout_id: Optional[str], external_id: Optional[str]) -> State:
        if not external_id:
            session = await self._call("GET", f"checkout/sessions/{checkout_id}")
            external_id = session.get("subscription")
            if not external_id:
                return State("ended" if session.get("status") == "expired" else "pending")
        sub = await self._call("GET", f"subscriptions/{external_id}")
        invoices = await self._call("GET", f"invoices?subscription={external_id}&status=paid&limit=100")
        items = (sub.get("items") or {}).get("data") or [{}]
        return State(
            self.STATUS.get(sub["status"], "pending"), external_id,
            # Newer API versions keep the period on the subscription's items
            _time(sub.get("current_period_end") or items[0].get("current_period_end")),
            bool(sub.get("cancel_at_period_end") or sub.get("cancel_at")),
            [
                Payment(i["id"], from_minor(i["amount_paid"], i["currency"].upper()), i["currency"].upper(),
                        _time((i.get("status_transitions") or {}).get("paid_at") or i["created"]),
                        i.get("hosted_invoice_url"))
                for i in invoices["data"] if i["amount_paid"] > 0
            ],
        )

    async def cancel(self, checkout_id: Optional[str], external_id: Optional[str], *, now: bool) -> None:
        if not external_id:
            await self._call("POST", f"checkout/sessions/{checkout_id}/expire")
        elif now:
            await self._call("DELETE", f"subscriptions/{external_id}")
        else:
            await self._call("POST", f"subscriptions/{external_id}", {"cancel_at_period_end": "true"})

    def read_webhook(self, headers: Mapping[str, str], body: bytes) -> List[str]:
        parts = [p.split("=", 1) for p in headers.get("stripe-signature", "").split(",") if "=" in p]
        sent = next((v for k, v in parts if k == "t"), "")
        expected = hmac.new(self.secrets["webhook_secret"].encode(), sent.encode() + b"." + body, hashlib.sha256)
        if not any(k == "v1" and hmac.compare_digest(v.encode(), expected.hexdigest().encode()) for k, v in parts):
            raise PaymentError("Wrong webhook signature")
        if not sent.isdigit() or abs(time.time() - int(sent)) > 300:
            raise PaymentError("Webhook is too old")
        item = json.loads(body)["data"]["object"]
        parent = ((item.get("parent") or {}).get("subscription_details") or {}).get("subscription")
        return [str(i) for i in (item.get("id"), item.get("subscription"), parent) if i]

    async def check(self) -> str:
        await self._call("GET", "subscriptions?limit=1")
        test = "_test_" in self.secrets["secret_key"]
        return "Stripe accepted the key." + (" It is a test key: no real money moves." if test else "")


class Razorpay:
    STATUS = {
        "created": "pending", "authenticated": "pending", "active": "active", "pending": "past_due",
        # halted and paused: retries are over or collection stopped, so the service is no longer paid for
        "halted": "ended", "paused": "ended", "cancelled": "ended", "completed": "ended", "expired": "ended",
    }

    def __init__(self, config: Dict[str, Any], secrets: Dict[str, str]) -> None:
        self.config, self.secrets = config, secrets

    async def _call(self, method: str, path: str, body: Any = None) -> Dict[str, Any]:
        auth = (self.config["key_id"], self.secrets["key_secret"])
        return await _request(method, f"{self.config['base_url']}/v1/{path}", auth=auth, json=body)

    async def create_checkout(self, order: Order) -> Checkout:
        plan = await self._call("POST", "plans", {
            "period": "monthly", "interval": 1,
            "item": {
                "name": order.plan_name, "amount": to_minor(order.amount, order.currency), "currency": order.currency,
            },
        })
        sub = await self._call("POST", "subscriptions", {
            "plan_id": plan["id"], "total_count": self.config["total_count"],
            "expire_by": int(time.time()) + 24 * 3600, "notes": {"reference": order.reference},
        })
        return Checkout(sub["short_url"], external_id=sub["id"])

    async def fetch_state(self, checkout_id: Optional[str], external_id: Optional[str]) -> State:
        sub = await self._call("GET", f"subscriptions/{external_id}")
        invoices = await self._call("GET", f"invoices?subscription_id={external_id}")
        return State(
            self.STATUS.get(sub["status"], "pending"), external_id, _time(sub.get("current_end")), None,
            [
                Payment(i["id"], from_minor(i["amount_paid"], i["currency"]), i["currency"],
                        _time(i["paid_at"]), i.get("short_url"))
                for i in invoices["items"] if i.get("status") == "paid" and i.get("paid_at")
            ],
        )

    async def cancel(self, checkout_id: Optional[str], external_id: Optional[str], *, now: bool) -> None:
        await self._call("POST", f"subscriptions/{external_id}/cancel", {"cancel_at_cycle_end": not now})

    def read_webhook(self, headers: Mapping[str, str], body: bytes) -> List[str]:
        expected = hmac.new(self.secrets["webhook_secret"].encode(), body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(headers.get("x-razorpay-signature", "").encode(), expected.encode()):
            raise PaymentError("Wrong webhook signature")
        entity = ((json.loads(body).get("payload") or {}).get("subscription") or {}).get("entity") or {}
        return [entity["id"]] if entity.get("id") else []

    async def check(self) -> str:
        await self._call("GET", "subscriptions?count=1")
        test = self.config["key_id"].startswith("rzp_test_")
        return "Razorpay accepted the key." + (" It is a test key: no real money moves." if test else "")


CLIENTS = {"stripe": Stripe, "razorpay": Razorpay}


def create_client(type_: str, config: Dict[str, Any], secrets: Dict[str, str]):
    return CLIENTS[type_](config, secrets)
