"""
Buying, keeping and losing a plan, against a running, newly installed API:

    API_URL=http://localhost:8000 SETUP_CODE=... python3 -m pytest tests/test_payments.py

Stripe and Razorpay are played by a small server in this process (see TEST_HOST
in test_platform_config.py).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from test_platform_config import HOST, Client, admin, pytestmark  # noqa: F401

DAY = 86400


class FakePayments:
    """Keeps subscriptions the way both providers do; tests change ``subs`` directly."""

    def __init__(self) -> None:
        self.subs: dict[str, dict] = {}
        self.sessions: dict[str, dict] = {}
        self.calls: list[tuple] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def _reply(self, data, status=200):
                body = json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _handle(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
                url = urlparse(self.path)
                parts = url.path.removeprefix("/v1/").split("/")
                auth = self.headers.get("Authorization", "")
                if auth == "Bearer sk_test_good":
                    form = {k: v[0] for k, v in parse_qs(raw).items()}
                    fake.calls.append((self.command, url.path, form))
                    self._reply(fake.stripe(self.command, parts, form, parse_qs(url.query)))
                elif auth == "Basic " + base64.b64encode(b"rzp_test_x:good").decode():
                    body = json.loads(raw) if raw else {}
                    fake.calls.append((self.command, url.path, body))
                    self._reply(fake.razorpay(self.command, parts, body, parse_qs(url.query)))
                else:
                    self._reply({"error": {"message": "Invalid key"}}, 401)

            do_GET = do_POST = do_DELETE = _handle

            def log_message(self, *_):
                pass

        self._http = ThreadingHTTPServer(("0.0.0.0", 0), Handler)
        self.url = f"http://{HOST}:{self._http.server_port}"
        threading.Thread(target=self._http.serve_forever, daemon=True).start()

    def stripe(self, method, parts, form, query):
        if parts[:2] == ["checkout", "sessions"]:
            if len(parts) == 2:
                sid = f"cs_{len(self.sessions)}"
                self.sessions[sid] = {"id": sid, "url": f"https://pay.example/{sid}", "status": "open",
                                      "subscription": None, "form": form}
                return self.sessions[sid]
            if parts[-1] == "expire":
                self.sessions[parts[2]]["status"] = "expired"
            return self.sessions[parts[2]]
        if parts[0] == "invoices":
            return {"data": self.subs[query["subscription"][0]]["invoices"]}
        if len(parts) == 1:
            return {"data": []}
        sub = self.subs[parts[1]]
        if method == "DELETE":
            sub["status"] = "canceled"
        elif method == "POST":
            sub["cancel_at_period_end"] = form["cancel_at_period_end"] == "true"
        return sub

    def razorpay(self, method, parts, body, query):
        if parts[0] == "plans":
            self.plan = body
            return {"id": "plan_1"}
        if parts[0] == "invoices":
            return {"items": self.subs[query["subscription_id"][0]]["invoices"]}
        if len(parts) == 1:
            if method == "GET":
                return {"items": []}
            sid = f"sub_r{len(self.subs)}"
            self.subs[sid] = {"id": sid, "status": "created", "short_url": f"https://rzp.example/{sid}",
                              "current_end": None, "invoices": []}
            return self.subs[sid]
        if parts[-1] == "cancel" and not body["cancel_at_cycle_end"]:
            self.subs[parts[1]]["status"] = "cancelled"
        return self.subs[parts[1]]

    def pay_stripe(self, session_id, amount=4900):
        sid = f"sub_s{len(self.subs)}"
        self.sessions[session_id].update(status="complete", subscription=sid)
        now = int(time.time())
        self.subs[sid] = {
            "id": sid, "status": "active", "cancel_at_period_end": False,
            "items": {"data": [{"current_period_end": now + 30 * DAY}]},
            "invoices": [{"id": f"in_{sid}", "amount_paid": amount, "currency": "usd", "created": now,
                          "status_transitions": {"paid_at": now}, "hosted_invoice_url": "https://pay.example/receipt"}],
        }
        return sid


@pytest.fixture(scope="module")
def fake():
    return FakePayments()


@pytest.fixture(scope="module")
def providers(admin, fake):  # noqa: F811
    common = {"kind": "payment"}
    specs = {
        "stripe": {"secret_key": "sk_test_good", "webhook_secret": "whsec_s", "base_url": fake.url, "api_version": "v"},
        "razorpay": {"key_id": "rzp_test_x", "key_secret": "good", "webhook_secret": "whsec_r",
                     "total_count": 12, "base_url": fake.url},
        "manual": {"instructions": "Bank account 42", "payment_link": None},
    }
    ids = {
        type_: admin.ok("POST", "/api/v1/admin/providers", {**common, "type": type_, "name": type_, "values": values})["id"]
        for type_, values in specs.items()
    }
    for id_ in ids.values():
        result = admin.ok("POST", f"/api/v1/admin/providers/{id_}/test")
        assert result["ok"], result
    return ids


class Customer(Client):
    def billing(self):
        return self.ok("GET", f"/api/v1/billing/subscription?org_id={self.org}")

    def buy(self, plan, provider_id):
        return self.ok("POST", "/api/v1/billing/checkout", {"org_id": self.org, "plan": plan, "provider_id": provider_id})

    def refresh(self, sub):
        time.sleep(4.1)  # refreshes closer together are answered from the database
        return self.ok("POST", f"/api/v1/billing/subscriptions/{sub['id']}/refresh")

    def cancel(self, sub):
        return self.ok("POST", f"/api/v1/billing/subscriptions/{sub['id']}/cancel")

    @property
    def plan(self):
        return self.ok("GET", f"/api/v1/billing/plan?org_id={self.org}")["plan"]


def customer() -> Customer:
    return Customer().register()


def webhook(provider_id, body, headers):
    return Client().http.post(f"/api/v1/payments/webhook/{provider_id}", content=body, headers=headers).status_code


def stripe_headers(body: bytes, secret="whsec_s", at=None):
    at = str(int(at or time.time()))
    digest = hmac.new(secret.encode(), at.encode() + b"." + body, hashlib.sha256).hexdigest()
    return {"Stripe-Signature": f"t={at},v1={digest}"}


def test_stripe_from_checkout_to_cancellation(providers, fake):
    buyer = customer()
    pending = buyer.buy("pro", providers["stripe"])["pending"]
    form = list(fake.sessions.values())[-1]["form"]
    assert form["line_items[0][price_data][unit_amount]"] == "4900" and form["customer_email"] == buyer.email
    assert buyer.buy("pro", providers["stripe"])["pending"]["id"] == pending["id"]  # clicked twice

    # Opening the payment page is not paying
    assert buyer.refresh(pending)["pending"]["status"] == "pending"
    assert buyer.plan == "starter"

    session = pending["checkout_url"].rsplit("/", 1)[1]
    sid = fake.pay_stripe(session)
    billing = buyer.refresh(pending)
    assert billing["pending"] is None and billing["current"]["status"] == "active" and buyer.plan == "pro"
    assert [p["amount"] for p in billing["payments"]] == [49.0]
    assert buyer.call("POST", "/api/v1/billing/checkout",
                      {"org_id": buyer.org, "plan": "pro", "provider_id": providers["stripe"]})[0] == 409

    billing = buyer.cancel(billing["current"])
    assert billing["current"]["cancel_at_period_end"] and fake.subs[sid]["cancel_at_period_end"]
    assert buyer.plan == "pro"  # paid until the end of the month

    fake.subs[sid]["status"] = "canceled"
    body = json.dumps({"data": {"object": {"id": sid}}}).encode()
    assert webhook(providers["stripe"], body, stripe_headers(body)) == 200
    assert buyer.billing()["current"] is None and buyer.plan == "starter"
    assert len(buyer.billing()["payments"]) == 1


def test_forged_and_replayed_webhooks(providers, fake):
    buyer = customer()
    session = buyer.buy("pro", providers["stripe"])["pending"]["checkout_url"].rsplit("/", 1)[1]
    body = json.dumps({"type": "checkout.session.completed", "data": {"object": {"id": session, "payment_status": "paid"}}}).encode()
    for headers in ({}, {"Stripe-Signature": "t=1,v1=x"}, stripe_headers(body, "guess"), stripe_headers(body, at=time.time() - 3600)):
        assert webhook(providers["stripe"], body, headers) == 400
    assert webhook(providers["manual"], body, stripe_headers(body)) == 400
    # Even a correctly signed claim is checked with the provider, where nothing was paid
    assert webhook(providers["stripe"], body, stripe_headers(body)) == 200
    assert buyer.plan == "starter"


def test_razorpay_and_switching_plans(providers, fake):
    buyer = customer()
    pending = buyer.buy("pro", providers["razorpay"])["pending"]
    sid = pending["checkout_url"].rsplit("/", 1)[1]
    assert fake.plan["item"]["amount"] == 4900
    now = int(time.time())
    fake.subs[sid].update(status="active", current_end=now + 30 * DAY, invoices=[
        {"id": "inv_1", "status": "paid", "paid_at": now, "amount_paid": 4900, "currency": "USD", "short_url": "https://r"}])
    body = json.dumps({"payload": {"subscription": {"entity": {"id": sid}}}}).encode()
    signature = hmac.new(b"whsec_r", body, hashlib.sha256).hexdigest()
    assert webhook(providers["razorpay"], body, {"X-Razorpay-Signature": "0" * 64}) == 400
    assert webhook(providers["razorpay"], body, {"X-Razorpay-Signature": signature}) == 200
    assert buyer.plan == "pro"

    # A failed renewal keeps the plan while Razorpay retries
    fake.subs[sid]["status"] = "pending"
    assert buyer.refresh(pending)["current"]["status"] == "past_due" and buyer.plan == "pro"
    fake.subs[sid]["status"] = "active"

    # Upgrading with another provider ends the first subscription, so nobody pays twice
    upgrade = buyer.buy("enterprise", providers["stripe"])["pending"]
    assert buyer.plan == "pro"
    fake.pay_stripe(upgrade["checkout_url"].rsplit("/", 1)[1], 19900)
    billing = buyer.refresh(upgrade)
    assert buyer.plan == "enterprise" and billing["current"]["plan"] == "enterprise"
    assert fake.subs[sid]["status"] == "cancelled"
    assert webhook(providers["razorpay"], body, {"X-Razorpay-Signature": signature}) == 200
    assert buyer.plan == "enterprise"  # the old one ending changes nothing


def test_manual_payment(admin, providers):  # noqa: F811
    buyer = customer()
    pending = buyer.buy("pro", providers["manual"])["pending"]
    assert pending["instructions"] == "Bank account 42" and pending["reference"]
    record = f"/api/v1/admin/manual-payments/{pending['id']}/record"
    assert buyer.call("POST", record)[0] == 403 and buyer.plan == "starter"
    assert pending["reference"] in [p["reference"] for p in admin.ok("GET", "/api/v1/admin/manual-payments")]
    admin.ok("POST", record)
    first = buyer.billing()["current"]
    assert buyer.plan == "pro" and first["status"] == "active"
    admin.ok("POST", record)  # next month, paid early
    assert buyer.billing()["current"]["period_end"] > first["period_end"]
    assert len(buyer.billing()["payments"]) == 2


def test_not_buying_after_all(providers, fake):
    buyer = customer()
    pending = buyer.buy("pro", providers["stripe"])["pending"]
    assert buyer.cancel(pending)["pending"] is None
    assert fake.sessions[pending["checkout_url"].rsplit("/", 1)[1]]["status"] == "expired"


def test_rules(admin, providers):  # noqa: F811
    buyer, other = customer(), customer()
    pending = buyer.buy("pro", providers["manual"])["pending"]
    for action in ("refresh", "cancel"):
        assert other.call("POST", f"/api/v1/billing/subscriptions/{pending['id']}/{action}")[0] == 403
    buy = {"org_id": buyer.org, "plan": "starter", "provider_id": providers["manual"]}
    assert buyer.call("POST", "/api/v1/billing/checkout", buy)[0] == 400  # free
    assert buyer.call("POST", "/api/v1/billing/checkout", {**buy, "plan": "pro", "provider_id": "nope"})[0] == 400

    status, message = admin.call("DELETE", f"/api/v1/admin/providers/{providers['manual']}")
    assert status == 400 and "Turn it off" in message
    listing = admin.http.get("/api/v1/admin/providers").text
    assert not any(secret in listing for secret in ("sk_test_good", "whsec_s", "whsec_r"))
