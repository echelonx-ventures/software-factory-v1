"""
Multi-Factor Authentication (MFA) with TOTP.

Generates TOTP secrets, QR codes for authenticator apps, and verifies
TOTP codes with clock-skew tolerance.

Environment variables:
    MFA_ISSUER_NAME - Display name in authenticator app (default: Software Factory)

Dependencies:
    pip install pyotp
"""

from __future__ import annotations

import hashlib
import os
import secrets
from typing import Optional

import pyotp

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
MFA_ISSUER_NAME: str = os.environ.get("MFA_ISSUER_NAME", "Software Factory")
MFA_WINDOW: int = 1  # Clock skew tolerance (±1 period)


class MFAError(Exception):
    """Raised when an MFA operation fails."""
    pass


# ---------------------------------------------------------------------------
# Secret generation
# ---------------------------------------------------------------------------

def generate_secret() -> str:
    """
    Generate a new base32 TOTP secret.

    Returns:
        A 32-character base32 string suitable for pyotp.TOTP.
    """
    return pyotp.random_base32()


# ---------------------------------------------------------------------------
# QR code URL
# ---------------------------------------------------------------------------

def get_qr_code_url(user_email: str, secret: str) -> str:
    """
    Generate an ``otpauth://`` URL for QR code generation.

    The resulting URL can be rendered as a QR code by any standard library
    (e.g. qrcode, pyqrcode) and scanned by authenticator apps.

    Args:
        user_email: The user's email (displayed in the authenticator app).
        secret: The base32 TOTP secret.

    Returns:
        otpauth:// URL string.
    """
    return pyotp.totp.TOTP(secret).provisioning_uri(
        name=user_email,
        issuer_name=MFA_ISSUER_NAME,
    )


# ---------------------------------------------------------------------------
# TOTP verification
# ---------------------------------------------------------------------------

def verify_totp(secret: str, code: str) -> bool:
    """
    Verify a TOTP code against the stored secret.

    Uses a window of ±1 period to accommodate clock skew between the
    server and the authenticator device.

    Args:
        secret: The user's stored base32 TOTP secret.
        code: The 6-digit code entered by the user.

    Returns:
        True if the code is valid, False otherwise.
    """
    try:
        totp = pyotp.TOTP(secret)
        # verify_with_counter not needed — we use time-based verification
        return totp.verify(code, valid_window=MFA_WINDOW) is not None
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Recovery codes
# ---------------------------------------------------------------------------

def generate_recovery_codes(count: int = 8) -> list[str]:
    """
    Generate one-time use recovery codes.

    Args:
        count: Number of recovery codes to generate (default 8).

    Returns:
        List of plaintext recovery codes.  These should be shown to the user
        once and stored hashed in the database.
    """
    codes = []
    for _ in range(count):
        codes.append(secrets.token_hex(4).upper())  # 8-char hex codes
    return codes


def hash_recovery_code(code: str) -> str:
    """Hash a recovery code for safe database storage."""
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def verify_recovery_code(code: str, hash: str) -> bool:
    """Verify a recovery code against its stored hash."""
    return hashlib.sha256(code.encode("utf-8")).hexdigest() == hash
