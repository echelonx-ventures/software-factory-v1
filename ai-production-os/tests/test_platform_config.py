"""
The admin panel's API, end to end against a running, newly installed API:

    API_URL=http://localhost:8000 SETUP_CODE=... python3 -m pytest tests/test_platform_config.py

External providers are played by small servers in this process, so the API must
be able to reach this machine (set TEST_HOST if that isn't 127.0.0.1).
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import socketserver
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

API_URL = os.environ.get("API_URL", "")
HOST = os.environ.get("TEST_HOST", "127.0.0.1")
pytestmark = pytest.mark.skipif(
    not (API_URL and os.environ.get("SETUP_CODE")), reason="API_URL and SETUP_CODE are not set"
)
PASSWORD = "Str0ng!Passw0rd#92"
CALLBACK = "https://example.com/api/auth/oauth/callback"


class Client:
    def __init__(self) -> None:
        self.http = httpx.Client(base_url=API_URL, timeout=30)
        self.email = f"{secrets.token_hex(6)}@example.com"

    def call(self, method: str, path: str, body=None):
        response = self.http.request(method, path, json=body)
        data = response.json()
        return response.status_code, data["data"] if response.is_success else data["error"]["message"]

    def ok(self, method: str, path: str, body=None):
        status, data = self.call(method, path, body)
        assert status < 300, f"{method} {path}: {status} {data}"
        return data

    def register(self) -> "Client":
        session = self.ok("POST", "/auth/register", {"email": self.email, "password": PASSWORD})
        self.http.headers["Authorization"] = f"Bearer {session['access_token']}"
        self.org = session["user"]["org_id"]
        return self


_admin: Client | None = None  # shared with test_payments.py: setup works only once


@pytest.fixture(scope="module")
def admin():
    global _admin
    if _admin is None:
        _admin = _set_up()
    return _admin


def _set_up() -> Client:
    client = Client()
    if not client.ok("GET", "/api/v1/site")["setup_required"]:
        pytest.skip("needs a new installation: this one already has an admin")
    client.register()
    setup = {"code": "wrong", "public_url": "https://example.com"}
    assert client.call("POST", "/api/v1/admin/setup", setup)[0] == 403
    assert client.call("GET", "/api/v1/admin/providers")[0] == 403
    client.ok("POST", "/api/v1/admin/setup", {**setup, "code": os.environ["SETUP_CODE"]})
    # The code works once
    assert Client().register().call("POST", "/api/v1/admin/setup", {**setup, "code": os.environ["SETUP_CODE"]})[0] == 409
    return client


class FakeProviders:
    """An OpenAI-style API and an OpenID Connect provider."""

    def __init__(self) -> None:
        self.identity: dict = {}
        self.challenge = ""
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def _json(self, data, status=200):
                body = json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/v1/models":
                    allowed = self.headers.get("Authorization") == "Bearer good-key"
                    self._json({"data": [{"id": "big"}, {"id": "small"}]} if allowed else {"error": "bad key"}, 200 if allowed else 401)
                elif self.path.endswith("openid-configuration"):
                    self._json({f"{n}_endpoint": f"{fake.url}/{n}" for n in ("authorization", "token", "userinfo")})
                else:
                    self._json(fake.identity)

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"])).decode()
                if self.path == "/token":
                    form = {k: v[0] for k, v in parse_qs(body).items()}
                    digest = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest())
                    good = form["client_secret"] == "good-secret" and digest.rstrip(b"=").decode() == fake.challenge
                    self._json({"access_token": "t"} if good else {"error": "invalid_grant"}, 200 if good else 400)
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'data: {"choices":[{"delta":{"content":"OK"},"finish_reason":"stop"}]}\n\n')

            def log_message(self, *_):
                pass

        self._http = ThreadingHTTPServer(("0.0.0.0", 0), Handler)
        self.url = f"http://{HOST}:{self._http.server_port}"
        threading.Thread(target=self._http.serve_forever, daemon=True).start()


class FakeMail:
    def __init__(self) -> None:
        self.messages: list[str] = []
        fake = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                self.wfile.write(b"220 test\r\n")
                while line := self.rfile.readline():
                    if line.upper().startswith(b"DATA"):
                        self.wfile.write(b"354 go\r\n")
                        text = b""
                        while (line := self.rfile.readline()) != b".\r\n":
                            text += line
                        fake.messages.append(text.decode().replace("=\r\n", "").replace("=3D", "="))
                    self.wfile.write(b"250 ok\r\n")

        self._server = socketserver.ThreadingTCPServer(("0.0.0.0", 0), Handler)
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, daemon=True).start()


@pytest.fixture(scope="module")
def fake():
    return FakeProviders()


def ai_values(fake, **changes):
    return {"base_url": f"{fake.url}/v1", "api_key": "good-key", "model": "big", "max_output_tokens": 9000,
            "timeout_seconds": 60, "input_price": 1, "output_price": 2, **changes}


def test_ai_provider(admin, fake):
    customer = Client().register()
    project = customer.ok("POST", "/api/v1/projects", {"name": "P", "prompt": "An app"})["id"]
    status, message = customer.call("POST", f"/api/v1/projects/{project}/build")
    assert status == 503 and "no AI provider" in message

    models = admin.ok("POST", "/api/v1/admin/providers/models",
                      {"type": "openai_compatible", "values": ai_values(fake, model="")})
    assert models == {"models": ["big", "small"]}

    status, message = admin.call("POST", "/api/v1/admin/providers", {
        "kind": "ai", "type": "openai_compatible", "name": "Fake", "values": ai_values(fake, model="", timeout_seconds=1)})
    assert status == 400 and message == "Model is required"

    provider = admin.ok("POST", "/api/v1/admin/providers", {
        "kind": "ai", "type": "openai_compatible", "name": "Fake", "values": ai_values(fake)})["id"]
    path = f"/api/v1/admin/providers/{provider}"
    assert admin.ok("POST", f"{path}/test")["ok"] is True

    listing = admin.http.get("/api/v1/admin/providers").text
    assert "good-key" not in listing and '"saved_secrets": ["api_key"]' in listing

    # An empty secret keeps the saved one, but never sends it to a new address
    edited = {"name": "Renamed", "values": ai_values(fake, api_key="", model="small"), "enabled": True}
    admin.ok("PUT", path, edited)
    assert admin.ok("POST", "/api/v1/admin/providers/models", {
        "type": "openai_compatible", "values": edited["values"], "provider_id": provider})["models"]
    edited["values"]["base_url"] = "https://attacker.example/v1"
    status, message = admin.call("PUT", path, edited)
    assert status == 400 and "again" in message

    customer.ok("POST", f"/api/v1/projects/{project}/build")


def test_email_provider_and_password_reset(admin):
    customer = Client().register()
    assert customer.call("POST", "/auth/password/forgot", {"email": customer.email})[0] == 503

    mail = FakeMail()
    values = {"host": HOST, "port": mail.port, "security": "none", "from_address": "hello@example.com"}
    broken = {**values, "port": 1}
    for name, config in (("Broken", broken), ("Works", values)):
        admin.ok("POST", "/api/v1/admin/providers", {"kind": "email", "type": "smtp", "name": name, "values": config})
    results = {
        p["name"]: admin.ok("POST", f"/api/v1/admin/providers/{p['id']}/test")["ok"]
        for p in admin.ok("GET", "/api/v1/admin/providers") if p["kind"] == "email"
    }
    assert results == {"Broken": False, "Works": True}
    assert f"To: {admin.email}" in mail.messages[0]

    # The first provider is down, so the second one delivers
    customer.ok("POST", "/auth/password/forgot", {"email": customer.email})
    deadline = time.monotonic() + 10
    while len(mail.messages) < 2 and time.monotonic() < deadline:
        time.sleep(0.1)
    token = mail.messages[1].split("https://example.com/reset-password#")[1].split()[0]
    customer.ok("POST", "/auth/password/reset", {"token": token, "new_password": "An0ther-Passw0rd!"})

    # From now on new customers must confirm their address before they cost or pay anything
    def newest_code(to: str) -> str:
        deadline = time.monotonic() + 10
        while True:
            for message in reversed(mail.messages):
                if f"To: {to}" in message:
                    return re.search(r"^Subject: (\d{6}) ", message, re.M)[1]
            assert time.monotonic() < deadline, "no code arrived"
            time.sleep(0.1)

    new, thief = Client().register(), Client().register()
    assert new.ok("GET", "/auth/me")["must_confirm_email"] is True
    assert admin.ok("GET", "/auth/me")["must_confirm_email"] is False
    project = new.ok("POST", "/api/v1/projects", {"name": "P", "prompt": "An app"})["id"]
    for path, body in ((f"/api/v1/projects/{project}/build", None),
                       ("/api/v1/billing/checkout", {"org_id": new.org, "plan": "pro", "provider_id": "x"})):
        status, message = new.call("POST", path, body)
        assert status == 403 and "confirm your email" in message
    code = newest_code(new.email)
    assert new.call("POST", "/auth/email/send-code")[0] == 429  # one was just sent
    assert thief.call("POST", "/auth/email/confirm", {"code": code})[0] == 400  # somebody else's code
    new.ok("POST", "/auth/email/confirm", {"code": f" {code[:3]} {code[3:]} "})
    assert new.ok("GET", "/auth/me")["must_confirm_email"] is False
    assert new.call("POST", f"/api/v1/projects/{project}/build")[0] != 403

    # Guessing ends after five tries, even with the right code
    code = newest_code(thief.email)
    for guess in range(4):  # one try was used above
        assert "not correct" in thief.call("POST", "/auth/email/confirm", {"code": f"x{guess}"})[1]
    assert "no longer valid" in thief.call("POST", "/auth/email/confirm", {"code": code})[1]
    assert thief.ok("GET", "/auth/me")["must_confirm_email"] is True

    for p in admin.ok("GET", "/api/v1/admin/providers"):
        if p["kind"] == "email":
            admin.ok("DELETE", f"/api/v1/admin/providers/{p['id']}")
    assert thief.ok("GET", "/auth/me")["must_confirm_email"] is False  # nobody is stuck without email


def test_sign_in_provider(admin, fake):
    provider = admin.ok("POST", "/api/v1/admin/providers", {
        "kind": "signin", "type": "oidc", "name": "Fake ID",
        "values": {"issuer": fake.url, "client_id": "id", "client_secret": "good-secret",
                   "scopes": "openid email", "trust_email": False}})["id"]
    assert admin.ok("POST", f"/api/v1/admin/providers/{provider}/test")["ok"] is True
    assert Client().ok("GET", "/api/v1/site")["sign_in_providers"] == [{"id": provider, "name": "Fake ID"}]

    def sign_in(**identity):
        client, verifier = Client(), secrets.token_urlsafe(48)
        fake.identity = identity
        url = client.ok("POST", f"/auth/oauth/{provider}/start",
                        {"redirect_uri": CALLBACK, "state": "s", "verifier": verifier})["url"]
        query = parse_qs(urlparse(url).query)
        assert query["redirect_uri"] == [CALLBACK] and query["state"] == ["s"]
        fake.challenge = query["code_challenge"][0]
        return client.call("POST", f"/auth/oauth/{provider}/finish",
                           {"code": "c", "redirect_uri": CALLBACK, "verifier": verifier})

    squatter = Client().register()  # registered someone else's address
    status, victim = sign_in(sub="1", email=squatter.email, email_verified=True, name="Real Owner")
    assert status == 200
    assert Client().call("POST", "/auth/login", {"email": squatter.email, "password": PASSWORD})[0] == 401

    status, again = sign_in(sub="1", email="moved@example.com", email_verified=True)
    assert again["user"]["id"] == victim["user"]["id"]
    assert sign_in(sub="2", email="claimed@example.com", email_verified=False)[0] == 400
    status, new = sign_in(sub="3", email=f"{secrets.token_hex(4)}@example.com", email_verified=True)
    assert status == 200 and new["user"]["org_id"]

    admin.ok("DELETE", f"/api/v1/admin/providers/{provider}")
    assert Client().ok("GET", "/api/v1/site")["sign_in_providers"] == []


def test_settings_apply_without_a_restart(admin):
    before = admin.ok("GET", "/api/v1/admin/settings")
    assert admin.call("PUT", "/api/v1/admin/settings", {"password_min_length": 2})[0] == 400
    assert admin.call("PUT", "/api/v1/admin/settings", {"nonsense": 1})[0] == 400
    try:
        admin.ok("PUT", "/api/v1/admin/settings", {"site_name": "Acme", "signup_enabled": False, "password_min_length": 20})
        time.sleep(11)  # the longest another API process may take to notice
        site = Client().ok("GET", "/api/v1/site")
        assert (site["site_name"], site["signup_enabled"], site["password_min_length"]) == ("Acme", False, 20)
        assert Client().call("POST", "/auth/register", {"email": "x@example.com", "password": PASSWORD})[0] == 403
    finally:
        admin.ok("PUT", "/api/v1/admin/settings", before)
        time.sleep(11)


def test_legal_pages(admin):
    before = admin.ok("GET", "/api/v1/admin/settings")
    visitor = Client()
    assert visitor.call("GET", "/api/v1/site/legal/terms")[0] == 404  # drafts are not public
    status, message = admin.call("PUT", "/api/v1/admin/settings", {"legal_published": True})
    assert status == 400 and "Legal name of your business" in message
    try:
        admin.ok("PUT", "/api/v1/admin/settings", {
            "legal_published": True, "business_name": "Acme Ltd", "business_address": "1 Main St",
            "governing_law": "India", "support_email": "help@example.com"})
        time.sleep(11)
        for page in ("terms", "privacy", "refunds"):
            text = visitor.ok("GET", f"/api/v1/site/legal/{page}")["text"]
            assert "help@example.com" in text and "{" not in text
        assert "Acme Ltd" in visitor.ok("GET", "/api/v1/site/legal/terms")["text"]
        assert visitor.call("GET", "/api/v1/site/legal/other")[0] == 404
    finally:
        admin.ok("PUT", "/api/v1/admin/settings", before)
        time.sleep(11)


def test_backups(admin):
    first = admin.ok("POST", "/api/v1/admin/backups")
    assert first[0]["status"] in ("requested", "running", "done", "failed")
    admin.ok("POST", "/api/v1/admin/backups")
    waiting = [b for b in admin.ok("GET", "/api/v1/admin/backups") if b["status"] == "requested"]
    assert len(waiting) <= 1
    assert Client().register().call("GET", "/api/v1/admin/backups")[0] == 403


def test_backup_storage_errors_are_explained(admin):
    values = {"endpoint": "http://127.0.0.1:9", "region": "auto", "bucket": "b", "folder": "f",
              "access_key_id": "id", "secret_access_key": "hidden-secret"}
    added = admin.ok("POST", "/api/v1/admin/providers", {"kind": "backup", "type": "s3", "name": "Store", "values": values})
    result = admin.ok("POST", f"/api/v1/admin/providers/{added['id']}/test")
    assert not result["ok"] and "Cannot reach the storage" in result["message"]
    assert "hidden-secret" not in json.dumps(admin.ok("GET", "/api/v1/admin/providers"))
    admin.ok("DELETE", f"/api/v1/admin/providers/{added['id']}")


def test_plans(admin):
    plans = admin.ok("GET", "/api/v1/admin/plans")
    customer = Client().register()
    assert admin.call("PUT", "/api/v1/admin/plans", [p for p in plans if not p["is_default"]])[0] == 400

    team = {**plans[0], "code": "team", "name": "Team", "price_monthly": 999, "currency": "INR",
            "builds": 0, "is_default": False}
    admin.ok("PUT", "/api/v1/admin/plans", [*plans, team])
    admin.ok("POST", f"/api/v1/billing/plan?org_id={customer.org}", {"plan": "team"})
    found = admin.ok("GET", f"/api/v1/admin/organizations?search={customer.email}")
    assert [o["plan"] for o in found] == ["team"]
    time.sleep(11)

    project = customer.ok("POST", "/api/v1/projects", {"name": "P", "prompt": "An app"})
    status, message = customer.call("POST", f"/api/v1/projects/{project['id']}/build")
    assert status == 429 and "0 of 0" in message

    status, message = admin.call("PUT", "/api/v1/admin/plans", plans)
    assert status == 400 and "still on: team" in message
