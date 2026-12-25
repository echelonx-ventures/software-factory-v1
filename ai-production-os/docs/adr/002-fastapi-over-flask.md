# ADR-002: FastAPI Over Flask for API Layer

**Date:** 2026-04-28
**Status:** Accepted
**Context:** API framework selection for production endpoints

## Context

The Software Factory V1 codebase contains two API implementations:

1. **Flask** (`app.py`): The V1 entry point serving the web UI at port 5000, handling prompt intake, graph building, and queue submission.
2. **FastAPI** (`ai-production-os/main.py`, `api/main.py`, `v3/backend/main.py`): The V2/V3 production APIs serving REST endpoints at port 8000.

As the project evolved from a single Flask app to a multi-service production system, we needed to standardize on one framework for all new API development.

Key requirements:

| Requirement | Priority |
|-------------|----------|
| Async support | Critical |
| Automatic OpenAPI docs | High |
| Request/response validation | High |
| Performance (concurrent connections) | High |
| Middleware ecosystem | Medium |
| Developer familiarity | Medium |

## Decision

We chose **FastAPI** for all production API endpoints. Flask remains only in `app.py` (V1) for backward compatibility with the existing web UI.

FastAPI is specified in `ai-production-os/requirements.txt` as `fastapi==0.115.0` and used throughout:

- `ai-production-os/main.py` -- Factory scheduler (V3)
- `api/main.py` -- V2 production API
- `v3/backend/main.py` -- V3 scheduler backend

The production API uses Gunicorn with Uvicorn workers (`gunicorn -k uvicorn.workers.UvicornWorker --workers 4 main:app`) as defined in `api/Dockerfile`.

## Consequences

### Positive

- **Automatic OpenAPI generation**: FastAPI generates `/docs` (Swagger UI) and `/redoc` endpoints automatically from Pydantic models, providing interactive API documentation without additional tooling.
- **Pydantic validation**: Request bodies (`AnalyzeReq`, `ScheduleReq`, `JobItem`) are validated automatically using Pydantic models, reducing boilerplate and catching invalid input early.
- **Async-first**: `async def` route handlers enable high-concurrency I/O-bound workloads. The Prometheus metrics endpoint uses `async def metrics_endpoint()` for non-blocking metric generation.
- **Performance**: Uvicorn (ASGI) handles concurrent connections more efficiently than Flask's synchronous WSGI model. This matters for the worker health check server, metrics endpoint, and API routes that query PostgreSQL and Redis.
- **Type safety**: Function signatures with type hints enable better IDE support and static analysis through `ruff` in the CI pipeline.
- **Middleware stack**: FastAPI's middleware architecture supports the layered approach used in production: `TraceMiddleware` -> `LoggingMiddleware` -> `PrometheusMiddleware` -> `BillingMiddleware` -> `HTTPCacheMiddleware`.

### Negative

- **Learning curve**: ASGI concepts (async/await, event loop, lifespan) are new for developers familiar with Flask's synchronous model.
- **Ecosystem maturity**: Flask has a larger plugin ecosystem (Flask-SQLAlchemy, Flask-Login, Flask-Migrate). FastAPI equivalents exist but are younger.
- **V1 migration cost**: The Flask app (`app.py`) cannot be trivially ported to FastAPI because it serves HTML templates (Jinja2). A full migration would require building a new frontend.
- **CSRF handling**: FastAPI does not include CSRF protection by default (unlike Flask-WTF). The V1 app implements CSRF via cookies; the FastAPI APIs use JWT tokens instead.

### Trade-offs Considered

| Alternative | Rejected Because |
|-------------|-----------------|
| Flask | Synchronous-only, no automatic validation, no OpenAPI generation, lower concurrency |
| Django REST Framework | Heavier weight, ORM coupling, slower startup time, more complex for API-only services |
| Starlette | Lower-level than FastAPI; would require rebuilding Pydantic validation, OpenAPI docs |
| Sanic | Younger ecosystem, fewer middleware integrations |
| Aiohttp | More boilerplate, no automatic docs, less type safety |

## References

- V2 API: `api/main.py`
- V3 Scheduler: `v3/backend/main.py`
- API Dockerfile: `api/Dockerfile` (Gunicorn + Uvicorn)
- Requirements: `ai-production-os/requirements.txt` (fastapi, uvicorn, gunicorn)
- V1 Flask (legacy): `app.py`
