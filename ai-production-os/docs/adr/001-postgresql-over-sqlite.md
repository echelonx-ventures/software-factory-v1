# ADR-001: PostgreSQL Over SQLite for Production

**Date:** 2026-04-28
**Status:** Accepted
**Context:** Database selection for Software Factory V1 production deployment

## Context

Software Factory V1 is an AI-powered software production pipeline that processes prompts through a multi-agent architecture. The system needs to store:

- User accounts and organization data (multi-tenant)
- Projects, tasks, and execution graphs (JSONB-heavy)
- Agent run telemetry (cost, tokens, timing)
- Artifacts, QA reports, and release packages
- Billing events and metering data

Early development used SQLite for simplicity (`ai-production-os/backend/main.py` used SQLite-backed project CRUD). We needed to select a production-grade database that supports the full multi-tenant schema defined in `ai-production-os/database/schema.sql`.

Key requirements:

| Requirement | Priority |
|-------------|----------|
| ACID transactions | Critical |
| JSONB column support | Critical |
| Multi-tenant row isolation | Critical |
| Concurrent read/write under load | High |
| Connection pooling | High |
| Backup/restore tooling | High |
| Full-text search | Medium |
| Replication/failover | Medium |

## Decision

We chose **PostgreSQL 16** as the production database. The choice is codified in `docker-compose.yml` (`image: postgres:16`), the production schema (`database/schema.sql`), and the environment configuration (`POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`).

SQLite was retained only for local development convenience in the V2 backend (`ai-production-os/backend/main.py`).

## Consequences

### Positive

- **JSONB support**: The `projects.graph` column is JSONB, enabling efficient querying of execution graph structures without a separate document store.
- **Connection pooling**: `asyncpg` (async) and `psycopg2-binary` (sync) provide robust pooling. The Docker compose configuration limits PostgreSQL to 512M memory with a connection pool managed by the application.
- **Multi-tenant isolation**: Row-level security and foreign key constraints (e.g., `projects.org_id REFERENCES organizations(id)`) enforce data separation between organizations.
- **Ecosystem**: SQLAlchemy ORM (`sqlalchemy==2.0.34` in requirements) provides a mature abstraction layer that works seamlessly with PostgreSQL.
- **Tooling**: `pg_isready` health checks, `pg_dump` backups, and pgAdmin for development are all well-established.
- **Replication**: Native streaming replication supports future HA requirements without migration.

### Negative

- **Operational complexity**: PostgreSQL requires more infrastructure than SQLite. The Docker Compose stack must manage volume mounts (`pgdata:/var/lib/postgresql/data`), health checks, and resource limits.
- **Memory overhead**: PostgreSQL baseline memory usage (~100MB) is higher than SQLite's near-zero footprint. The container is capped at 512M.
- **Migration cost**: Moving from SQLite to PostgreSQL required rewriting the V2 backend schema. The initial migration (`migrations/001_init.sql`) handles this.
- **Licensing**: PostgreSQL uses the PostgreSQL License (permissive, OSI-approved), but some enterprise extensions (e.g., Citus) require commercial licensing.

### Trade-offs Considered

| Alternative | Rejected Because |
|-------------|-----------------|
| SQLite | No concurrent writes, no JSONB, no multi-tenant isolation, no replication |
| MySQL/MariaDB | Weaker JSON support, less mature ORM ecosystem, slower JSONB queries |
| MongoDB | No transactions (until v4+), weaker relational integrity for org/projects/tasks |
| CockroachDB | Higher operational complexity, less mature tooling, overkill for current scale |
| Turso (libSQL) | Emerging technology, smaller ecosystem, SQLite-compatible but less proven |

## References

- Production schema: `ai-production-os/database/schema.sql`
- Docker Compose: `ai-production-os/docker-compose.yml` (postgres service, line 5)
- Requirements: `ai-production-os/requirements.txt` (psycopg2-binary, asyncpg, sqlalchemy)
- V2 API: `api/main.py` (uses PostgreSQL via DATABASE_URL)
