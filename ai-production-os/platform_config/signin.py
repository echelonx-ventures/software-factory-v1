"""Signing in through an external provider (OAuth 2.0 authorization code flow with PKCE)."""

from __future__ import annotations

import base64
import hashlib
from typing import Any, Dict, Optional
from urllib.parse import urlencode

import httpx


class SignInError(Exception):
    """The provider rejected the sign-in or is set up incorrectly."""


async def _call(method: str, url: str, **kwargs: Any) -> Any:
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.request(method, url, **kwargs)
        data = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise SignInError(f"No usable reply from {url}: {exc}") from exc
    if response.status_code >= 400:
        detail = data.get("error_description") or data.get("error") or data.get("message") if isinstance(data, dict) else ""
        raise SignInError(f"{url} returned {response.status_code}: {detail}")
    return data


async def _oidc_endpoints(config: Dict[str, Any]) -> Dict[str, str]:
    data = await _call("GET", config["issuer"] + "/.well-known/openid-configuration")
    try:
        return {k: data[k] for k in ("authorization_endpoint", "token_endpoint", "userinfo_endpoint")}
    except (KeyError, TypeError) as exc:
        raise SignInError(f"The issuer's configuration has no {exc}") from exc


async def authorize_url(type_: str, config: Dict[str, Any], redirect_uri: str, state: str, verifier: str) -> str:
    """Where to send the visitor to sign in."""
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    if type_ == "github":
        url, scopes = config["web_url"] + "/login/oauth/authorize", "read:user user:email"
    else:
        url, scopes = (await _oidc_endpoints(config))["authorization_endpoint"], config["scopes"]
    query = urlencode({
        "client_id": config["client_id"], "redirect_uri": redirect_uri, "response_type": "code",
        "scope": scopes, "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
    })
    return f"{url}{'&' if '?' in url else '?'}{query}"


async def fetch_identity(
    type_: str, config: Dict[str, Any], secrets: Dict[str, str], code: str, redirect_uri: str, verifier: str
) -> Dict[str, Optional[str]]:
    """
    Exchange the code for who signed in: ``id``, ``name`` and ``email``.

    ``email`` is ``None`` unless the provider has verified it.
    """
    form = {
        "grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri, "code_verifier": verifier,
        "client_id": config["client_id"], "client_secret": secrets["client_secret"],
    }
    if type_ == "github":
        token = await _token(config["web_url"] + "/login/oauth/access_token", form)
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        user = await _call("GET", config["api_url"] + "/user", headers=headers)
        # The profile's own email is whatever the user typed
        emails = await _call("GET", config["api_url"] + "/user/emails", headers=headers)
        email = next((e["email"] for e in emails if e.get("primary") and e.get("verified")), None)
        return {"id": str(user["id"]), "name": user.get("name") or user.get("login"), "email": email}

    endpoints = await _oidc_endpoints(config)
    token = await _token(endpoints["token_endpoint"], form)
    user = await _call("GET", endpoints["userinfo_endpoint"], headers={"Authorization": f"Bearer {token}"})
    if not user.get("sub"):
        raise SignInError("The provider did not say who signed in")
    verified = user.get("email_verified") in (True, "true") or config.get("trust_email")
    return {"id": str(user["sub"]), "name": user.get("name"), "email": user.get("email") if verified else None}


async def _token(url: str, form: Dict[str, str]) -> str:
    data = await _call("POST", url, data=form, headers={"Accept": "application/json"})
    if not data.get("access_token"):  # GitHub reports errors with status 200
        raise SignInError(f"No access token: {data.get('error_description') or data.get('error')}")
    return data["access_token"]


async def check(type_: str, config: Dict[str, Any], secrets: Dict[str, str]) -> str:
    """Test the configuration as far as possible without a person signing in."""
    if type_ == "github":
        try:
            await _token(config["web_url"] + "/login/oauth/access_token", {
                "client_id": config["client_id"], "client_secret": secrets["client_secret"], "code": "test",
            })
        except SignInError as exc:
            # A made-up code is refused either way; the reason tells whether the credentials are right
            if "code" not in str(exc).split("No access token:")[-1]:
                raise
        return "GitHub accepted the client ID and secret."
    await _oidc_endpoints(config)
    return "The provider was found. Sign in with it once to check the client ID and secret."
