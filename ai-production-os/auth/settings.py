"""JWT settings shared by token creation and verification."""

from __future__ import annotations

import os

ALGORITHM: str = "HS256"


def _load_secret() -> str:
    """Read the signing secret, refusing to run with a guessable one."""
    secret = os.environ.get("JWT_SECRET_KEY", "")
    if len(secret) < 32 or secret.startswith("change-me"):
        raise RuntimeError(
            "JWT_SECRET_KEY must be set to a random value of at least 32 characters. "
            "Generate one with: openssl rand -hex 32"
        )
    return secret


SECRET_KEY: str = _load_secret()
