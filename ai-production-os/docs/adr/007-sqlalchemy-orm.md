# ADR-007: SQLAlchemy ORM for Database Abstraction

**Date:** 2026-04-28
**Status:** Accepted
**Context:** Database access layer for PostgreSQL

## Context

The production database uses PostgreSQL with a schema containing 10+ tables (users, organizations, projects, project_modules, tasks, artifacts, agent_runs, qa_reports, release_packages, billing_events). The data access layer must support:

- CRUD operations for all entities
- Complex queries (joins, aggregations, JSONB filtering)
- Connection pooling
- Migration management
- Async and sync access patterns

The project uses `sqlalchemy==2.0.34` in `ai-production-os/requirements.txt`.

## Decision

We chose **SQLAlchemy 2.0** as the ORM and query builder layer between application code and PostgreSQL. The project uses SQLAlchemy's modern 2.0-style syntax (select(), insert(), update(), delete() with `session.execute()`).

## Consequences

### Positive

- **Database independence**: SQLAlchemy abstracts the underlying SQL dialect. While PostgreSQL is the primary target, the ORM layer enables testing with SQLite for local development.
- **Type-safe models**: SQLAlchemy 2.0's `Mapped[]` and `mapped_column()` syntax provides type hints that work with static analyzers and IDEs.
- **JSONB support**: SQLAlchemy handles PostgreSQL JSONB columns natively. The `projects.graph` (JSONB execution graph) and `tasks.input_payload`/`output_payload` columns are mapped as Python dicts.
- **Connection pooling**: SQLAlchemy's `QueuePool` manages database connections with configurable pool size, max overflow, and recycle timeout. This is critical for the API server handling concurrent requests.
- **Migration support**: SQLAlchemy works with Alembic for schema migrations. The project has `migrations/001_init.sql` as the initial migration.
- **Async support**: `asyncpg` (also in requirements.txt) provides an async driver. SQLAlchemy's `AsyncSession` enables non-blocking database access in async route handlers.
- **Expression language**: The SQLAlchemy expression language enables building complex queries programmatically, including JSONB containment queries (`cast(col['key'].as_string() == 'value')`).

### Negative

- **Learning curve**: SQLAlchemy 2.0 introduced breaking changes from 1.4. Developers familiar with 1.x must learn the new `select()`, `session.execute()`, and `Mapped[]` patterns.
- **N+1 query risk**: Relationships loaded lazily can cause N+1 query problems. The application must use `joinedload()` or `selectinload()` strategically.
- **Query transparency**: Generated SQL is not always obvious from ORM code. Debugging slow queries requires enabling SQL echo or using `str(query)`.
- **Migration friction**: Schema changes require Alembic migration scripts. Manual SQL migrations (like `001_init.sql`) must be kept in sync with model definitions.
- **Overhead**: ORM adds a small performance penalty over raw SQL. For the current workload (API requests, not batch processing), this is negligible.

### Trade-offs Considered

| Alternative | Rejected Because |
|-------------|-----------------|
| Raw SQL (psycopg2) | More boilerplate, no type safety, manual result mapping |
| Tortoise ORM | Younger ecosystem, less mature JSONB support |
| Django ORM | Tied to Django framework; the project uses FastAPI |
| Peewee | Simpler but lacks async support and advanced features |
| SQLModel | Built on SQLAlchemy; adds Pydantic integration but narrower adoption |
| Prisma | Node.js-focused; Python support is newer and less mature |

## References

- Requirements: `ai-production-os/requirements.txt` (sqlalchemy, psycopg2-binary, asyncpg)
- Schema: `ai-production-os/database/schema.sql`
- Initial migration: `ai-production-os/migrations/001_init.sql`
