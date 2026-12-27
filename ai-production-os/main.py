
import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import os
import sys
from fastapi import FastAPI, Request
from fastapi.responses import Response, HTMLResponse, JSONResponse

from fastapi.middleware.cors import CORSMiddleware

from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

# Observability
from core.logging_config import LoggingMiddleware, get_logger
from core.metrics import PrometheusMiddleware
from core.trace import TraceMiddleware
from core.error_handler import setup_error_handling
from core.health import get_health_response

# API Versioning
from core.api_versioning import (
    VersionNegotiationMiddleware,
    register_version_endpoint,
    CURRENT_VERSION,
    SUPPORTED_VERSIONS,
)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "ai-production-os"))

# ---------------------------------------------------------------------------
# New feature routers and middleware
# ---------------------------------------------------------------------------
from api.endpoints import router as project_endpoint_router
from api.dashboard import router as dashboard_router
from api.cache_admin import router as cache_admin_router
from api.auth_endpoints import router as auth_router
from api.compliance import router as compliance_router
from api.cookies import router as cookies_router
from core.billing_middleware import BillingMiddleware
from core.config_store import keep_reloading, reload
from core.database import get_session_context
from core.subscriptions import keep_reconciling
from core.http_cache import HTTPCacheMiddleware
from api.gateway_middleware import GatewayMiddleware

# Versioned v1 router
from api.v1 import router as v1_router

# ---------------------------------------------------------------------------
# OpenAPI configuration
# ---------------------------------------------------------------------------

API_CONTACT = {
    "name": "AI Production OS API Team",
    "url": "https://factory.ai/developers",
    "email": "api-support@factory.ai",
}

API_LICENSE_INFO = {
    "name": "Apache 2.0",
    "url": "https://www.apache.org/licenses/LICENSE-2.0.html",
}

API_DESCRIPTION = """
## AI Production OS API

Enterprise-grade API for AI-powered software development.

### Features
- **Project Management**: Create, update, and manage AI build projects
- **Build Orchestration**: Trigger builds, monitor progress, download artifacts
- **Quality Assurance**: Automated QA reports with severity scoring
- **Cost Analytics**: Track and estimate build costs across projects
- **Dashboard**: Org-level metrics, quota usage, and system health
- **Teams**: Organization and member management with RBAC
- **Billing**: Usage tracking, invoices, and plan management
- **Audit Trail**: Complete audit log of all actions

### Authentication
All API endpoints (except version info) require a valid Bearer JWT token.
Include the token in the `Authorization` header:

```
Authorization: Bearer <your-token>
```

### Rate Limiting
Rate limits vary by subscription tier. Check the `X-RateLimit-Remaining`
header to monitor your usage. When exceeded, you will receive a `429` response.

### Versioning
API versioning is URL-based: `/api/v1/...`.
Use the `Accept: application/vnd.factory.v1+json` header for version negotiation.
Call `GET /api/version` for current version information.

### Error Format
All errors follow a consistent format:

```json
{
    "detail": "Human-readable error message",
    "error_code": "PROJECT_NOT_FOUND",
    "request_id": "abc123"
}
```

### SDKs
- Python: `pip install ai-factory-sdk`
- JavaScript: `npm install @ai-factory/sdk`
"""

# ---------------------------------------------------------------------------
# Custom OpenAPI schema generator
# ---------------------------------------------------------------------------

def custom_openapi_schema():
    """Generate a custom OpenAPI schema with security schemes and server URLs."""
    if app.openapi_schema:
        return app.openapi_schema

    from fastapi.openapi.utils import get_openapi

    app.openapi_schema = get_openapi(
        title="AI Production OS API",
        version="1.0.0",
        description=API_DESCRIPTION,
        contact=API_CONTACT,
        license_info=API_LICENSE_INFO,
        routes=app.routes,
        tags=[
            {"name": "v1-projects", "description": "Project CRUD, builds, artifacts, cost, and audit trail"},
            {"name": "v1-auth", "description": "Authentication: login, refresh, logout, user info"},
            {"name": "v1-dashboard", "description": "Org overview, builds, cost breakdown, quota, system metrics"},
            {"name": "v1-qa", "description": "Quality assurance: reports, runs, history, summary"},
            {"name": "v1-cost", "description": "Cost analytics: project costs, trends, estimates"},
            {"name": "v1-audit", "description": "Audit trail: log queries, user actions, resource history"},
            {"name": "v1-billing", "description": "Billing: usage, invoices, payments, plan management"},
            {"name": "v1-teams", "description": "Teams: organizations, members, roles, project sharing"},
            {"name": "version", "description": "API version information and deprecation schedule"},
            {"name": "projects", "description": "Legacy project endpoints (unversioned)"},
            {"name": "dashboard", "description": "Legacy dashboard endpoints (unversioned)"},
            {"name": "ceo-dashboard", "description": "CEO dashboard metrics"},
            {"name": "qa-reports", "description": "Legacy QA report endpoints"},
            {"name": "cost-analytics", "description": "Legacy cost analytics endpoints"},
            {"name": "audit-trail", "description": "Legacy audit trail endpoints"},
            {"name": "queue", "description": "Legacy queue management"},
        ],
    )

    app.openapi_schema["components"]["securitySchemes"] = {
        "BearerAuth": {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
            "description": "JWT Bearer token for API authentication",
        },
        "ApiKeyAuth": {
            "type": "apiKey",
            "in": "header",
            "name": "X-API-Key",
            "description": "API key for programmatic access",
        },
        "OAuth2": {
            "type": "oauth2",
            "flows": {
                "authorizationCode": {
                    "authorizationUrl": "/oauth/authorize",
                    "tokenUrl": "/oauth/token",
                    "refreshUrl": "/oauth/refresh",
                    "scopes": {
                        "read": "Read access",
                        "write": "Write access",
                        "admin": "Admin access",
                    },
                },
            },
        },
    }

    app.openapi_schema["security"] = [{"BearerAuth": []}]

    app.openapi_schema["servers"] = [
        {"url": "https://api.factory.ai", "description": "Production"},
        {"url": "https://staging-api.factory.ai", "description": "Staging"},
        {"url": "http://localhost:8000", "description": "Local development"},
    ]

    app.openapi_schema["x-api-changelog"] = "/docs/API_CHANGELOG.md"

    return app.openapi_schema


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    async with get_session_context() as session:
        await reload(session)
    tasks = [asyncio.create_task(keep_reloading()), asyncio.create_task(keep_reconciling())]
    yield
    for task in tasks:
        task.cancel()


app = FastAPI(
    lifespan=lifespan,
    title="AI Production OS API",
    version="1.0.0",
    description=API_DESCRIPTION,
    contact=API_CONTACT,
    license_info=API_LICENSE_INFO,
    docs_url=None,
    redoc_url=None,
)

app.openapi = custom_openapi_schema

limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# Browsers use the website's own address, so no other origin is allowed by default
_origins = [o for o in os.environ.get("CORS_ORIGINS", "").split(",") if o]

app.add_middleware(

    CORSMiddleware,

    allow_origins=_origins,

    allow_credentials=True,

    allow_methods=["*"],

    allow_headers=["*"],

    expose_headers=["X-Device", "X-Session-Id"],

)

# ---------------------------------------------------------------------------
# Middleware stack (order matters: outermost first)
# ---------------------------------------------------------------------------
app.add_middleware(TraceMiddleware)
app.add_middleware(LoggingMiddleware)
app.add_middleware(PrometheusMiddleware)
# Billing middleware - tracks all API calls and enforces quotas
app.add_middleware(BillingMiddleware)

# API version negotiation
app.add_middleware(VersionNegotiationMiddleware)
# HTTP cache headers middleware - adds Cache-Control, ETag, Last-Modified
app.add_middleware(HTTPCacheMiddleware)
# Gateway middleware - outermost: rate limiting, circuit breaker,
# idempotency, bulkhead isolation, validation, compression, response envelope
app.add_middleware(GatewayMiddleware)

# Global error handler
setup_error_handling(app)

logger = get_logger("factory-scheduler")

@app.get("/")

@limiter.limit("20/minute")
def root(request: Request):

    logger.info("root_accessed")
    return {"status":"scheduler_running"}

@app.get("/health")

@limiter.limit("20/minute")
def health(request: Request):

    """Real health check with dependency verification (503 when unusable)."""
    report = get_health_response()
    return JSONResponse(report, status_code=503 if report["status"] == "unhealthy" else 200)

@app.get("/metrics")
async def metrics_endpoint():
    """Prometheus metrics endpoint."""
    from prometheus_client import generate_latest, CONTENT_TYPE_LATEST
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


# ============================================================================
# New feature routers (projects CRUD, dashboard, billing, teams, webhooks)
# ============================================================================

# Rate limits for new endpoints
_project_limiter = Limiter(key_func=get_remote_address)

# Project CRUD endpoints (with RBAC + billing integration)
app.include_router(project_endpoint_router)

# Dashboard endpoints
app.include_router(dashboard_router)

# Cache administration endpoints
app.include_router(cache_admin_router)

# GDPR/CCPA Compliance endpoints
app.include_router(compliance_router)

# Cookie consent endpoints
app.include_router(cookies_router)

# Enterprise authentication endpoints
app.include_router(auth_router)

# ============================================================================
# Documentation and Developer Portal Routes
# ============================================================================

TEMPLATE_DIR = os.path.join(os.path.dirname(__file__), "templates")


@app.get("/docs", response_class=HTMLResponse, tags=["documentation"])
async def swagger_ui():
    """Swagger UI documentation page with dark theme."""
    with open(os.path.join(TEMPLATE_DIR, "swagger.html"), "r") as f:
        return HTMLResponse(content=f.read())


@app.get("/redoc", response_class=HTMLResponse, tags=["documentation"])
async def redoc_ui():
    """ReDoc documentation page."""
    return """<!DOCTYPE html>
<html>
<head>
    <title>AI Production OS - API Reference (ReDoc)</title>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <link href="https://fonts.googleapis.com/css?family=Montserrat:300,400,700|Roboto:300,400,700" rel="stylesheet">
    <style>
        body { margin: 0; padding: 0; }
        .hdr { background: linear-gradient(135deg, #1a1e2e, #0d1117); border-bottom: 1px solid #30363d; padding: 16px 24px; }
        .hdr h1 { color: #c9d1d9; font-size: 22px; margin: 0 0 6px; font-family: Montserrat, sans-serif; }
        .hdr a { color: #58a6ff; text-decoration: none; margin-right: 16px; font-size: 13px; }
    </style>
</head>
<body>
    <div class="hdr">
        <h1>AI Production OS API Reference</h1>
        <a href="/docs">Swagger UI</a><a href="/developers">Developer Portal</a><a href="/openapi.json">OpenAPI JSON</a>
    </div>
    <redoc spec-url="/openapi.json" hide-download-button="true"
        theme='{"colors":{"primary":{"main":"#58a6ff"},"text":{"primary":"#c9d1d9","secondary":"#8b949e"},"border":{"dark":"#30363d"},"background":{"primary":"#0d1117","secondary":"#161b22"}},"typography":{"fontFamily":"-apple-system,BlinkMacSystemFont,Segoe UI,sans-serif","codes":{"fontFamily":"SF Mono,Fira Code,monospace"}},"rightPanel":{"backgroundColor":"#161b22"}}'></redoc>
    <script src="https://cdn.redoc.ly/redoc/latest/bundles/redoc.standalone.js"></script>
</body>
</html>"""


@app.get("/openapi.json", response_class=JSONResponse, tags=["documentation"])
async def get_openapi_spec():
    """Raw OpenAPI 3.1 specification in JSON format."""
    return JSONResponse(content=custom_openapi_schema())


@app.get("/developers", response_class=HTMLResponse, tags=["documentation"])
async def developer_portal():
    """Developer portal with quick start, SDK links, and API console."""
    with open(os.path.join(TEMPLATE_DIR, "api_portal.html"), "r") as f:
        return HTMLResponse(content=f.read())


# ============================================================================
# Version 1 API Router (new endpoints go here)
# ============================================================================

# Register /api/version endpoint
register_version_endpoint(app)

# Include the v1 API router under /api/v1 prefix
app.include_router(v1_router, prefix="/api/v1")
