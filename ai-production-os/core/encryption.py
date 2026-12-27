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

from typing import Optional

from sqlalchemy.engine.interfaces import Dialect
from sqlalchemy.sql.sqltypes import TypeDecorator, String

from platform_config.crypto import decrypt_pii, encrypt_pii  # noqa: F401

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
