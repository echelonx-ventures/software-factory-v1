"""
Access control: what a stranger or a lower-ranked member must not be able to do.

``test_every_route_requires_login`` calls the app directly and always runs. The rest
attack a running API and need API_URL, for example:

    API_URL=http://localhost:8000 python3 -m pytest tests/test_access_control.py
"""

from __future__ import annotations

import asyncio
import base64
import os
import re
import secrets
import time
import uuid

import httpx
import pyotp
import pytest

API_URL = os.environ.get("API_URL", "")
live = pytest.mark.skipif(not API_URL, reason="API_URL is not set")
PASSWORD = "Str0ng!Passw0rd#92"

# Reachable without signing in, on purpose
PUBLIC = {
    "/", "/health", "/metrics", "/docs", "/redoc", "/developers", "/openapi.json", "/api/version",
    "/auth/register", "/auth/login", "/auth/login/mfa", "/auth/refresh",
    "/auth/password/forgot", "/auth/password/reset",
    "/auth/oauth/{provider_id}/start", "/auth/oauth/{provider_id}/finish", "/site", "/site/legal/{page}", "/site/places",
    "/payments/webhook/{provider_id}",
    "/auth/saml/metadata", "/auth/saml/acs",
}


def test_every_route_requires_login():
    """Calls each documented endpoint without signing in; none but PUBLIC may get past 401."""
    os.environ["GATEWAY_ENABLED"] = "false"  # so that no request is turned away for another reason
    os.environ.setdefault("PII_ENCRYPTION_KEY", base64.b64encode(bytes(32)).decode())
    from main import app

    async def call_all() -> dict[str, int]:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return {
                f"{method.upper()} {path}": (
                    await client.request(method, re.sub(r"\{[^}]+\}", str(uuid.uuid4()), path), json={})
                ).status_code
                for path, operations in app.openapi()["paths"].items()
                for method in operations
                if path.removeprefix("/api/v1") not in PUBLIC
            }

    answers = asyncio.run(call_all())
    assert len(answers) > 100  # the list of endpoints was really read
    assert {route: status for route, status in answers.items() if status != 401} == {}


class User:
    def __init__(self) -> None:
        self.email = f"{secrets.token_hex(6)}@example.com"
        self.http = httpx.Client(base_url=API_URL, timeout=20)
        session = self.ok("POST", "/auth/register", json={"email": self.email, "password": PASSWORD})
        self.id, self.org = session["user"]["id"], session["user"]["org_id"]
        self.use(session)

    def use(self, session: dict) -> None:
        self.http.headers["Authorization"] = f"Bearer {session['access_token']}"

    def status(self, method: str, path: str, **kwargs) -> int:
        return self.http.request(method, path, **kwargs).status_code

    def ok(self, method: str, path: str, **kwargs):
        response = self.http.request(method, path, **kwargs)
        assert response.status_code < 300, f"{method} {path}: {response.status_code} {response.text}"
        return response.json()["data"]


@pytest.fixture(scope="module")
def owner():
    user = User()
    user.project = user.ok("POST", "/api/v1/projects", json={"name": "P", "prompt": "secret plan"})["id"]
    return user


@pytest.fixture(scope="module")
def stranger():
    return User()


@live
def test_stranger_is_kept_out_of_everything(owner, stranger):
    org, project = owner.org, owner.project
    attempts = [
        ("GET", f"/api/v1/teams/orgs/{org}/members", None),
        ("POST", f"/api/v1/teams/orgs/{org}/members", {"user_id": stranger.id, "role": "owner"}),
        ("PATCH", f"/api/v1/teams/orgs/{org}/members/{owner.id}", {"role": "viewer"}),
        ("DELETE", f"/api/v1/teams/orgs/{org}/members/{owner.id}", None),
        ("POST", f"/api/v1/teams/projects/{project}/share", {"user_id": stranger.id, "permission": "owner"}),
        ("DELETE", f"/api/v1/teams/projects/{project}/share/{owner.id}", None),
        *[("GET", f"/api/v1/billing/{page}?org_id={org}", None)
          for page in ("usage", "subscription", "plan", "plans")],
        ("POST", "/api/v1/billing/checkout", {"org_id": org, "plan": "pro", "provider_id": "x"}),
        ("POST", f"/api/v1/billing/plan?org_id={org}", {"plan": "enterprise"}),
        ("GET", f"/api/v1/audit/logs?org_id={org}", None),
        ("GET", f"/api/v1/audit/users/{owner.id}/actions", None),
        ("GET", f"/api/v1/audit/resources/project/{project}", None),
        ("POST", "/api/v1/audit/log", {"org_id": org, "action": "x", "resource_type": "project"}),
        ("GET", f"/api/v1/cost/projects/{project}", None),
        ("GET", f"/api/v1/cost/projects/{project}/trend", None),
        ("GET", f"/api/v1/cost/orgs/{org}/monthly", None),
        ("GET", f"/api/v1/qa/projects/{project}", None),
        ("GET", f"/api/v1/qa/projects/{project}/history", None),
        ("POST", f"/api/v1/qa/projects/{project}", None),
        ("GET", f"/api/v1/dashboard/overview?org_id={org}", None),
        *[(method, base + path, body) for base in ("/projects", "/api/v1/projects") for method, path, body in [
            ("GET", f"?org_id={org}", None), ("GET", f"/{project}", None),
            ("PUT", f"/{project}", {"name": "mine"}), ("DELETE", f"/{project}", None),
            ("POST", f"/{project}/build", None), ("GET", f"/{project}/status", None),
            ("GET", f"/{project}/artifacts", None), ("GET", f"/{project}/download", None),
        ]],
        ("POST", "/api/v1/projects", {"name": "x", "prompt": "x", "org_id": org}),
    ]
    got = {(m, p): stranger.status(m, p, json=b) for m, p, b in attempts}
    assert {k: v for k, v in got.items() if v != 403} == {}


@live
def test_operator_routes_are_closed_to_customers(owner):
    attempts = [
        ("GET", "/admin/cache/stats"), ("GET", "/admin/cache/keys"), ("POST", "/admin/cache/clear"),
        ("GET", "/dashboard/metrics"), ("GET", "/api/v1/dashboard/metrics"),
        *[("GET", f"/api/v1/admin/{page}")
          for page in ("catalog", "providers", "settings", "plans", "organizations", "manual-payments")],
        ("POST", f"/api/v1/admin/manual-payments/{uuid.uuid4()}/record"),
        ("PUT", "/api/v1/admin/settings"), ("PUT", "/api/v1/admin/plans"), ("POST", "/api/v1/admin/providers"),
        ("PUT", "/api/v1/admin/providers/order"), ("POST", "/api/v1/admin/providers/models"),
        *[(m, f"/api/v1/admin/providers/{uuid.uuid4()}{p}")
          for m, p in (("PUT", ""), ("DELETE", ""), ("POST", "/test"))],
    ]
    assert {owner.status(m, p) for m, p in attempts} == {403}
    assert owner.status("POST", "/api/v1/admin/setup", json={"code": "", "public_url": "https://x.io"}) == 403
    # Not even an owner can upgrade without paying
    assert owner.status("POST", f"/api/v1/billing/plan?org_id={owner.org}", json={"plan": "pro"}) == 403


@live
def test_owner_keeps_access(owner):
    for path in (
        f"/api/v1/teams/orgs/{owner.org}/members", f"/api/v1/billing/usage?org_id={owner.org}",
        f"/api/v1/billing/plan?org_id={owner.org}", f"/api/v1/audit/logs?org_id={owner.org}",
        f"/api/v1/audit/users/{owner.id}/actions", f"/api/v1/audit/resources/project/{owner.project}",
        f"/api/v1/cost/projects/{owner.project}", f"/api/v1/cost/orgs/{owner.org}/monthly",
        "/api/v1/cost/modules", "/api/v1/cost/models", "/api/v1/qa/summary",
    ):
        owner.ok("GET", path)


@live
def test_admin_cannot_outrank_the_owner():
    boss, admin, member = User(), User(), User()
    members = f"/api/v1/teams/orgs/{boss.org}/members"
    boss.ok("POST", members, json={"user_id": admin.id, "role": "admin"})
    admin.ok("POST", members, json={"user_id": member.id, "role": "member"})

    assert admin.status("PATCH", f"{members}/{admin.id}", json={"role": "owner"}) == 403
    assert admin.status("PATCH", f"{members}/{member.id}", json={"role": "owner"}) == 403
    assert admin.status("PATCH", f"{members}/{boss.id}", json={"role": "viewer"}) == 403
    assert admin.status("DELETE", f"{members}/{boss.id}") == 403
    assert member.status("POST", members, json={"user_id": User().id, "role": "viewer"}) == 403
    assert member.status("DELETE", f"{members}/{admin.id}") == 403
    member.ok("DELETE", f"{members}/{member.id}")  # leaving is allowed
    assert boss.status("DELETE", f"{members}/{boss.id}") == 400  # the last owner can't


@live
def test_new_organizations_start_on_the_lowest_plan_and_are_limited():
    user = User()  # already owns a workspace
    statuses = []
    for _ in range(3):
        response = user.http.post(
            "/api/v1/teams/orgs",
            json={"name": "More", "slug": secrets.token_hex(6), "plan": "enterprise"},
        )
        statuses.append(response.status_code)
        if response.status_code == 200:
            org = response.json()["data"]["org_id"]
            assert user.ok("GET", f"/api/v1/billing/plan?org_id={org}")["plan"] == "starter"
    assert statuses == [200, 200, 409]


@live
def test_account_deletion_request_is_private(owner, stranger):
    request = owner.ok("POST", "/compliance/delete-account", json={})["request_id"]
    assert stranger.status("GET", f"/compliance/deletion/{request}") == 404
    assert stranger.status("POST", f"/compliance/deletion/{request}/cancel") == 404
    owner.ok("POST", f"/compliance/deletion/{request}/cancel")


@live
def test_mfa():
    user = User()
    secret = user.ok("POST", "/auth/mfa/setup", json={"password": PASSWORD})["secret"]
    totp = pyotp.TOTP(secret)
    wrong = f"{(int(totp.now()) + 500_000) % 1_000_000:06d}"
    assert user.status("POST", "/auth/mfa/enable", json={"secret": secret, "totp_code": wrong}) == 400
    codes = user.ok("POST", "/auth/mfa/enable", json={"secret": secret, "totp_code": totp.now()})["recovery_codes"]

    def first_step() -> str:
        login = user.ok("POST", "/auth/login", json={"email": user.email, "password": PASSWORD})
        assert "access_token" not in login
        return login["pending_token"]

    def second_step(code: str) -> int:
        return user.status("POST", "/auth/login/mfa", json={"pending_token": first_step(), "totp_code": code})

    anonymous = httpx.Client(base_url=API_URL, headers={"Authorization": f"Bearer {first_step()}"})
    assert anonymous.get("/auth/me").status_code == 401  # password alone is not enough
    assert second_step(wrong) == 401
    assert second_step(totp.now()) == 200
    assert second_step(codes[0]) == 200
    assert second_step(codes[0]) == 401  # single use

    # Signing in with the password again must not reset the guess counter
    pending = first_step()
    guesses = [
        user.status("POST", "/auth/login/mfa", json={"pending_token": pending, "totp_code": wrong})
        for _ in range(5)
    ]
    assert guesses[-1] == 423
    assert user.status("POST", "/auth/login", json={"email": user.email, "password": PASSWORD}) == 423


@live
def test_forged_sign_ins(stranger):
    assert stranger.status("POST", "/auth/password/reset", json={"token": "guess", "new_password": PASSWORD}) == 400
    assert stranger.status(
        "POST", "/auth/saml/acs", data={"SAMLResponse": "x"},
        headers={"X-SAML-IdP-Cert": "attacker", "X-SAML-Entity-ID": "attacker"},
    ) == 501
    finish = {"code": "x", "redirect_uri": "https://x.io", "verifier": "x"}
    assert stranger.status("POST", f"/auth/oauth/{uuid.uuid4()}/finish", json=finish) == 404


@live
def test_login_does_not_reveal_accounts(owner):
    def attempt(email: str) -> tuple[int, str, float]:
        started = time.monotonic()
        response = httpx.post(f"{API_URL}/auth/login", json={"email": email, "password": "wrong"})
        return response.status_code, response.json()["error"]["message"], time.monotonic() - started

    known, unknown = attempt(owner.email), attempt("nobody@example.com")
    assert known[:2] == unknown[:2]
