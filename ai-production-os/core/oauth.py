"""
OAuth2 / OIDC provider integration.

Supports Google and GitHub OAuth2 flows with automatic account creation
and linking by email address.

Environment variables:
    GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET
    GITHUB_CLIENT_ID, GITHUB_CLIENT_SECRET
    OAUTH_CALLBACK_URL  (e.g. https://api.example.com/auth/oauth/callback)
"""

from __future__ import annotations

import os
from typing import Any, Optional
from urllib.parse import urlencode

import httpx

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
GOOGLE_CLIENT_ID: str = os.environ.get("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET: str = os.environ.get("GOOGLE_CLIENT_SECRET", "")
GITHUB_CLIENT_ID: str = os.environ.get("GITHUB_CLIENT_ID", "")
GITHUB_CLIENT_SECRET: str = os.environ.get("GITHUB_CLIENT_SECRET", "")
OAUTH_CALLBACK_URL: str = os.environ.get("OAUTH_CALLBACK_URL", "http://localhost:8000/auth/oauth/callback")

# ---------------------------------------------------------------------------
# Provider configurations
# ---------------------------------------------------------------------------

PROVIDERS: dict[str, dict[str, Any]] = {
    "google": {
        "authorize_url": "https://accounts.google.com/o/oauth2/v2/auth",
        "token_url": "https://oauth2.googleapis.com/token",
        "userinfo_url": "https://www.googleapis.com/oauth2/v2/userinfo",
        "client_id": GOOGLE_CLIENT_ID,
        "client_secret": GOOGLE_CLIENT_SECRET,
        "scopes": ["openid", "email", "profile"],
    },
    "github": {
        "authorize_url": "https://github.com/login/oauth/authorize",
        "token_url": "https://github.com/login/oauth/access_token",
        "userinfo_url": "https://api.github.com/user",
        "client_id": GITHUB_CLIENT_ID,
        "client_secret": GITHUB_CLIENT_SECRET,
        "scopes": ["read:user", "user:email"],
    },
}


class OAuthError(Exception):
    """Raised when an OAuth operation fails."""
    pass


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def get_auth_url(provider: str, state: Optional[str] = None) -> str:
    """
    Build the OAuth2 authorization URL for the given provider.

    Args:
        provider: One of ``"google"``, ``"github"``.
        state: Optional CSRF state parameter.

    Returns:
        Full authorization URL with query parameters.

    Raises:
        OAuthError: If the provider is unknown or not configured.
    """
    provider = provider.lower()
    config = PROVIDERS.get(provider)
    if config is None:
        raise OAuthError(f"Unknown OAuth provider: {provider}")
    if not config["client_id"]:
        raise OAuthError(f"OAuth provider {provider} is not configured (missing client_id)")

    params: dict[str, str] = {
        "client_id": config["client_id"],
        "redirect_uri": OAUTH_CALLBACK_URL,
        "response_type": "code",
        "scope": " ".join(config["scopes"]),
        "state": state or "",
    }

    # GitHub-specific: add approval_prompt
    if provider == "github":
        params["approval_prompt"] = "auto"

    return f"{config['authorize_url']}?{urlencode(params)}"


async def callback(provider: str, code: str) -> dict[str, Any]:
    """
    Exchange an authorization code for user info.

    Args:
        provider: One of ``"google"``, ``"github"``.
        code: The authorization code from the OAuth redirect.

    Returns:
        Dict with keys: ``email``, ``name``, ``provider``, ``provider_user_id``,
        ``access_token``.

    Raises:
        OAuthError: On any failure during token exchange or user info retrieval.
    """
    provider = provider.lower()
    config = PROVIDERS.get(provider)
    if config is None:
        raise OAuthError(f"Unknown OAuth provider: {provider}")

    async with httpx.AsyncClient(timeout=30) as client:
        # Step 1: Exchange code for access token
        token_data = await _exchange_token(client, provider, config, code)
        access_token = token_data.get("access_token")
        if not access_token:
            raise OAuthError("No access_token in token response")

        # Step 2: Fetch user info
        user_info = await _fetch_userinfo(client, provider, config, access_token)

    return {
        "email": user_info.get("email"),
        "name": user_info.get("name") or user_info.get("login"),
        "provider": provider,
        "provider_user_id": str(user_info.get("id")),
        "access_token": access_token,
        "refresh_token": token_data.get("refresh_token"),
        "token_expires_in": token_data.get("expires_in"),
    }


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

async def _exchange_token(
    client: httpx.AsyncClient,
    provider: str,
    config: dict[str, Any],
    code: str,
) -> dict[str, Any]:
    """Exchange authorization code for access token."""
    data = {
        "client_id": config["client_id"],
        "client_secret": config["client_secret"],
        "code": code,
        "grant_type": "authorization_code",
        "redirect_uri": OAUTH_CALLBACK_URL,
    }

    # GitHub uses form-encoded body with Accept header
    headers = {}
    if provider == "github":
        headers["Accept"] = "application/json"

    resp = await client.post(config["token_url"], data=data, headers=headers or None)
    if resp.status_code not in (200, 201):
        raise OAuthError(
            f"Token exchange failed ({resp.status_code}): {resp.text}"
        )
    return resp.json()


async def _fetch_userinfo(
    client: httpx.AsyncClient,
    provider: str,
    config: dict[str, Any],
    access_token: str,
) -> dict[str, Any]:
    """Fetch user profile from the provider's userinfo endpoint."""
    if provider == "github":
        # GitHub userinfo needs special headers and email fetch
        headers = {"Authorization": f"token {access_token}", "Accept": "application/json"}
        resp = await client.get(config["userinfo_url"], headers=headers)
        if resp.status_code != 200:
            raise OAuthError(f"Failed to fetch user info: {resp.text}")
        user_info = resp.json()

        # GitHub may not return email in main profile; fetch separately
        if not user_info.get("email"):
            email_resp = await client.get(
                "https://api.github.com/user/emails",
                headers={"Authorization": f"token {access_token}", "Accept": "application/json"},
            )
            if email_resp.status_code == 200:
                emails = email_resp.json()
                for e in emails:
                    if e.get("primary") and e.get("verified"):
                        user_info["email"] = e["email"]
                        break

        return user_info

    else:
        # Google (standard OpenID Connect userinfo)
        resp = await client.get(
            config["userinfo_url"],
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if resp.status_code != 200:
            raise OAuthError(f"Failed to fetch user info: {resp.text}")
        return resp.json()


def is_provider_configured(provider: str) -> bool:
    """Check if a provider has been configured with client credentials."""
    config = PROVIDERS.get(provider.lower())
    if config is None:
        return False
    return bool(config.get("client_id") and config.get("client_secret"))
