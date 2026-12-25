"""
Auth package — enterprise authentication with JWT, MFA, OAuth, and SAML.

Exports:
- get_current_user: FastAPI dependency for JWT auth
- get_current_user_or_dev: Dev-mode auth dependency
- require_mfa_verified: Dependency that requires MFA-verified tokens
- security: HTTPBearer security scheme
"""

from .auth_middleware import (
    get_current_user,
    get_current_user_or_dev,
    require_mfa_verified,
    security,
)

__all__ = [
    "get_current_user",
    "get_current_user_or_dev",
    "require_mfa_verified",
    "security",
]
