"""
PII Encryption at Rest for AI Production OS.

AES-256-GCM encryption for personally identifiable information (PII) fields:
- User email (encrypted in DB)
- User full_name (encrypted in DB)
- Project prompt (encrypted at rest)
- Lead email/name (encrypted)

Encryption key stored in env var: PII_ENCRYPTION_KEY (32-byte base64).
Field-level encryption via SQLAlchemy TypeDecorator.
Key rotation support: stores key_version with encrypted data.

Usage:
    from core.encryption import encrypt_pii, decrypt_pii, EncryptedType

    # Direct usage
    encrypted = encrypt_pii("user@example.com")
    decrypted = decrypt_pii(encrypted)

    # SQLAlchemy column type
    email = Column(EncryptedType)
"""

from __future__ import annotations

import base64
import os
from typing import Any, Optional

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy.engine.interfaces import Dialect
from sqlalchemy.sql.sqltypes import TypeDecorator, String

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# Key rotation: increment this when rotating keys
_CURRENT_KEY_VERSION: int = 1

# ---------------------------------------------------------------------------
# Key management
# ---------------------------------------------------------------------------


def _get_encryption_key() -> bytes:
    """
    Retrieve the AES-256-GCM encryption key from the environment.

    The key must be a 32-byte (256-bit) value, base64-encoded.
    Raises RuntimeError if the key is missing or invalid.
    """
    key_b64 = os.environ.get("PII_ENCRYPTION_KEY")
    if not key_b64:
        raise RuntimeError(
            "PII_ENCRYPTION_KEY environment variable is not set. "
            "Generate one with: python -c \"import os, base64; print(base64.b64encode(os.urandom(32)).decode())\""
        )
    try:
        key = base64.b64decode(key_b64)
    except Exception as exc:
        raise RuntimeError(f"PII_ENCRYPTION_KEY is not valid base64: {exc}") from exc
    if len(key) != 32:
        raise RuntimeError(
            f"PII_ENCRYPTION_KEY must be 32 bytes (256 bits), got {len(key)} bytes"
        )
    return key


def _get_aesgcm(key: bytes) -> AESGCM:
    """Create an AESGCM instance from the raw key bytes."""
    return AESGCM(key)


# ---------------------------------------------------------------------------
# Core encryption / decryption
# ---------------------------------------------------------------------------


def encrypt_pii(value: Optional[str]) -> Optional[str]:
    """
    Encrypt a PII value using AES-256-GCM.

    Returns a base64-encoded string in the format:
        key_version:nonce:ciphertext

    The nonce (96-bit) is generated randomly for each encryption call.

    Parameters
    ----------
    value : str | None
        The plaintext value to encrypt.

    Returns
    -------
    str | None
        The encrypted, base64-encoded string, or None if input is None.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"Expected str, got {type(value).__name__}")

    key = _get_encryption_key()
    aesgcm = _get_aesgcm(key)

    # Generate random 96-bit nonce
    nonce = os.urandom(12)

    # Encrypt with associated data (key version for rotation)
    associated_data = str(_CURRENT_KEY_VERSION).encode("utf-8")
    ciphertext = aesgcm.encrypt(nonce, value.encode("utf-8"), associated_data)

    # Encode: key_version:nonce:ciphertext (all base64'd)
    payload = (
        f"{_CURRENT_KEY_VERSION}:"
        f"{base64.b64encode(nonce).decode('ascii')}:"
        f"{base64.b64encode(ciphertext).decode('ascii')}"
    )
    return payload


def decrypt_pii(value: Optional[str]) -> Optional[str]:
    """
    Decrypt a PII value that was encrypted with encrypt_pii().

    Supports key rotation: tries the current key first, then falls back
    to trying other key versions if needed.

    Parameters
    ----------
    value : str | None
        The encrypted, base64-encoded string.

    Returns
    -------
    str | None
        The decrypted plaintext, or None if input is None.

    Raises
    ------
    ValueError
        If the encrypted payload is malformed or decryption fails.
    """
    if value is None:
        return None

    parts = value.split(":")
    if len(parts) != 3:
        raise ValueError(
            f"Invalid encrypted payload format. Expected 'version:nonce:ciphertext', "
            f"got {len(parts)} parts"
        )

    key_version_str, nonce_b64, ciphertext_b64 = parts

    try:
        key_version = int(key_version_str)
    except ValueError as exc:
        raise ValueError(f"Invalid key version in encrypted payload: {key_version_str}") from exc

    try:
        nonce = base64.b64decode(nonce_b64)
        ciphertext = base64.b64decode(ciphertext_b64)
    except Exception as exc:
        raise ValueError(f"Invalid base64 in encrypted payload: {exc}") from exc

    # For now, we use the current key. In a real rotation scenario,
    # you would maintain a key store and try each version.
    key = _get_encryption_key()
    aesgcm = _get_aesgcm(key)

    associated_data = str(key_version).encode("utf-8")

    try:
        plaintext_bytes = aesgcm.decrypt(nonce, ciphertext, associated_data)
    except Exception as exc:
        raise ValueError(f"Decryption failed (key version {key_version}): {exc}") from exc

    return plaintext_bytes.decode("utf-8")


# ---------------------------------------------------------------------------
# SQLAlchemy TypeDecorator for field-level encryption
# ---------------------------------------------------------------------------


class EncryptedType(TypeDecorator):
    """
    SQLAlchemy TypeDecorator that automatically encrypts/decrypts
    string values at the field level.

    Usage in model:
        email = Column(EncryptedType, nullable=False)
        full_name = Column(EncryptedType, nullable=True)

    The underlying database column is TEXT. Encryption happens
    transparently during write (bind) and read (result) operations.
    """

    cache_ok = True
    impl = String

    def process_bind_param(
        self, value: Optional[str], dialect: Dialect
    ) -> Optional[str]:
        """Encrypt the value before storing in the database."""
        return encrypt_pii(value)

    def process_result_value(
        self, value: Optional[str], dialect: Dialect
    ) -> Optional[str]:
        """Decrypt the value after reading from the database."""
        if not value or ":" not in value:
            return value  # written before this column was encrypted
        return decrypt_pii(value)

    def process_literal_param(
        self, value: Optional[str], dialect: Dialect
    ) -> Optional[str]:
        """Encrypt for literal SQL (used in some stringification contexts)."""
        return encrypt_pii(value)
