# ADR-005: JWT Authentication Design

**Date:** 2026-04-28
**Status:** Accepted
**Context:** Authentication mechanism for multi-tenant API access

## Context

The Software Factory V1 API serves multiple organizations, each with multiple users. The authentication system must support:

- User authentication (login/signup)
- Token-based session management
- Role-based access control (owner, admin, member)
- Organization-level data isolation
- Stateless verification (for API scalability)
- Token expiration and refresh

The auth schema is defined in `ai-production-os/auth/schema.sql` with `users`, `sessions`, and `org_members` tables.

## Decision

We chose **JWT (JSON Web Tokens)** using the `python-jose[cryptography]` library for token generation/verification, combined with **Passlib + Argon2** for password hashing.

Dependencies in `ai-production-os/requirements.txt`:
- `python-jose[cryptography]==3.3.0`
- `passlib[bcrypt]==1.7.4`
- `argon2-cffi==23.1.0`

The authentication dependency `get_current_user` is imported from the `auth` module and used across all protected endpoints in `api/main.py` and `v3/backend/main.py`.

## Consequences

### Positive

- **Stateless verification**: JWT tokens are self-contained. The API server verifies the signature without querying the database for each request, enabling horizontal scaling.
- **Session tracking**: The `sessions` table (`auth/schema.sql`) stores active sessions with `token`, `user_id`, and `expires_at`, enabling session revocation when needed.
- **Password security**: Passlib supports bcrypt and Argon2 (the latter being the winner of the Password Hashing Competition). The `users.password_hash` column stores the hash.
- **RBAC integration**: The `org_members` table maps `(org_id, user_id, role)` enabling fine-grained organization-level permissions. The JWT payload includes the user's role.
- **Token expiration**: JWT tokens include an `exp` claim. Sessions have an `expires_at` column for server-side expiration tracking.
- **Multi-tenant scoping**: Each token is scoped to a user, and the `org_members` table ensures users can only access resources within their organizations.

### Negative

- **Token revocation complexity**: Stateless JWTs cannot be revoked without a server-side check against the `sessions` table. This partially undermines the stateless benefit. The system must check session validity on every request or implement a token denylist in Redis.
- **Token size**: JWT tokens include the user ID, role, and org membership, making them larger than opaque session tokens. This adds overhead to every request header.
- **Clock skew**: JWT expiration relies on server clocks being synchronized. Clock drift can cause premature or delayed token expiration.
- **Key management**: The JWT signing key must be rotated periodically. The current implementation does not include automated key rotation.
- **No built-in refresh**: The system does not implement refresh tokens. Users must re-authenticate when tokens expire.

### Trade-offs Considered

| Alternative | Rejected Because |
|-------------|-----------------|
| Session cookies | Requires server-side session store, harder to scale across API instances |
| API keys | Simpler but no user context, harder to manage per-user permissions |
| OAuth 2.0 / OIDC | Overkill for first-party auth; planned for SSO/SAML enterprise feature |
| Mutual TLS | Too complex for API consumers; better for service-to-service auth |
| Signed URLs | Only works for read access; does not support mutation operations |

### Security Considerations

- **Signing algorithm**: Must use RS256 or ES256 (asymmetric) rather than HS256 (symmetric) for production to enable key rotation without re-signing all tokens.
- **Token lifetime**: Access tokens should be short-lived (15-60 minutes). Long-lived sessions should use the `sessions` table with a separate refresh mechanism.
- **CSRF protection**: The V1 Flask app uses CSRF tokens via cookies. The FastAPI APIs use JWT in the `Authorization` header, which is not vulnerable to CSRF but requires protection against XSS.
- **Password policy**: Must enforce minimum password length, complexity, and check against common password lists.

## References

- Auth schema: `ai-production-os/auth/schema.sql`
- Requirements: `ai-production-os/requirements.txt` (python-jose, passlib, argon2-cffi)
- API usage: `v3/backend/main.py` (line 286: `user: dict = Depends(get_current_user)`)
- Enterprise SSO: `ai-production-os/enterprise/features.md` (listed as future feature)
