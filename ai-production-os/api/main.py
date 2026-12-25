import os
import json
import zipfile
import uuid
import redis
from fastapi import FastAPI, HTTPException, Depends, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
from sqlalchemy.ext.asyncio import AsyncSession

# Observability
from core.logging_config import LoggingMiddleware, get_logger
from core.metrics import PrometheusMiddleware
from core.trace import TraceMiddleware
from core.error_handler import setup_error_handling
from core.health import get_health_response

# Production database layer
from core.database import get_db_session, health_check, close_engine
from core.repositories import ProjectRepository
from core.audit import AuditLogger, AuditMiddleware

# New modules
from api.qa_reports import router as qa_router
from api.ceo_dashboard import router as dashboard_router
from api.cost_analytics import router as cost_router
from api.audit import router as audit_router
from api.backup import router as backup_router
from api.cache_admin import router as cache_admin_router
from core.http_cache import HTTPCacheMiddleware
from api.gateway_middleware import GatewayMiddleware

app = FastAPI()

limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

_origins = os.environ.get(
    "CORS_ORIGINS", "http://localhost:3000,http://localhost:5000"
).split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Observability middleware
app.add_middleware(TraceMiddleware)
app.add_middleware(LoggingMiddleware)
app.add_middleware(PrometheusMiddleware)

# Audit middleware - auto-logs all mutating requests
app.add_middleware(AuditMiddleware)

# HTTP cache headers - adds Cache-Control, ETag, Last-Modified to GET responses
app.add_middleware(HTTPCacheMiddleware)

# Gateway middleware - rate limiting, circuit breaker, idempotency,
# bulkhead isolation, validation, compression, response envelope
app.add_middleware(GatewayMiddleware)

# Session attachment middleware - stores DB session in request.state for audit middleware
@app.middleware("http")
async def attach_session_to_request(request: Request, call_next):
    """Attach DB session to request.state for use by audit middleware."""
    factory = request.app.state.session_factory
    async with factory() as session:
        request.state.db_session = session
        try:
            response = await call_next(request)
            await session.commit()
            return response
        except Exception:
            await session.rollback()
            raise


# Global error handler
setup_error_handling(app)

# ---------------------------------------------------------------------------
# New API routers
# ---------------------------------------------------------------------------
app.include_router(qa_router)
app.include_router(dashboard_router)
app.include_router(cost_router)
app.include_router(audit_router)
app.include_router(cache_admin_router)

logger = get_logger("ai-production-os-api")

# ---------------------------------------------------------------------------
# Legacy Redis queue (preserved for backward compatibility)
# ---------------------------------------------------------------------------
r = redis.Redis(
    host=os.environ.get("REDIS_HOST", "redis"),
    port=int(os.environ.get("REDIS_PORT", 6379)),
    password=os.environ.get("REDIS_PASSWORD"),
    decode_responses=True,
)


@app.on_event("shutdown")
async def shutdown_event():
    await close_engine()


@app.on_event("startup")
async def startup_event():
    """Initialize the session factory for use by the session middleware and warm cache."""
    from core.database import get_session_factory
    from core.cache_warmer import warm_on_startup, start_background_warming
    app.state.session_factory = get_session_factory()

    # Pre-populate cache with hot data (fire-and-forget)
    import asyncio
    asyncio.create_task(warm_on_startup(get_session_factory()))
    start_background_warming(get_session_factory())


class ProjectIn(BaseModel):
    name: str = Field(..., max_length=256)
    prompt: str = Field(..., max_length=5000)
    org_id: str = "default"
    user_id: str = "default"


def build_graph(prompt: str) -> dict:
    """Build a project execution graph from a prompt description."""
    p = prompt.lower()
    modules = ["planning"]

    if any(x in p for x in ["frontend", "ui", "website", "dashboard", "marketplace"]):
        modules.append("frontend")

    if any(x in p for x in ["backend", "api", "booking", "payment", "auth"]):
        modules.append("backend")

    modules.extend(["database", "qa", "review", "release"])

    nodes = []
    seq = 1
    for m in modules:
        nodes.append({"seq": seq, "module": m})
        seq += 1

    return {"nodes": nodes}


@app.get("/")
@limiter.limit("20/minute")
async def home():
    logger.info("home_accessed")
    return {"status": "running", "schema": "production"}


@app.get("/health")
@limiter.limit("20/minute")
async def health():
    """Real health check with PostgreSQL dependency verification."""
    return await health_check()


@app.get("/metrics")
async def metrics_endpoint():
    """Prometheus metrics endpoint."""
    from prometheus_client import generate_latest, CONTENT_TYPE_LATEST
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/dashboard")
async def dashboard_page():
    """Serve the CEO dashboard HTML page."""
    template_path = os.path.join(os.path.dirname(__file__), "..", "templates", "dashboard.html")
    with open(template_path, "r") as f:
        return Response(content=f.read(), media_type="text/html")


@app.post("/projects")
@limiter.limit("5/minute")
async def create_project(
    data: ProjectIn,
    session: AsyncSession = Depends(get_db_session),
):
    """Create a project using the unified production schema."""
    graph = build_graph(data.prompt)

    repo = ProjectRepository(session)
    project = await repo.create(
        org_id=data.org_id,
        user_id=data.user_id,
        name=data.name,
        prompt=data.prompt,
        graph=graph,
    )

    # Audit log the creation
    audit = AuditLogger(session)
    await audit.log_create(
        resource_type="project",
        resource_id=str(project.id),
        org_id=data.org_id,
        user_id=data.user_id,
        details={"name": project.name, "graph_nodes": len(graph["nodes"])},
    )

    # Push to legacy Redis queue for backward compatibility
    r.lpush("jobs", str(project.id))

    logger.info("project_created", project_id=str(project.id), org_id=data.org_id)
    return {"project_id": str(project.id), "graph": graph}


@app.get("/projects")
@limiter.limit("20/minute")
async def list_projects(
    session: AsyncSession = Depends(get_db_session),
    org_id: str = "default",
):
    """List all projects with multi-tenant org_id filtering."""
    repo = ProjectRepository(session)
    projects = await repo.list(org_id=org_id)
    return [
        {
            "id": str(p.id),
            "name": p.name,
            "status": p.status,
            "created_at": str(p.created_at),
        }
        for p in projects
    ]


@app.get("/projects/{pid}")
@limiter.limit("20/minute")
async def get_project(
    pid: str,
    session: AsyncSession = Depends(get_db_session),
    org_id: str = "default",
):
    """Get a single project by ID, scoped to org."""
    repo = ProjectRepository(session)
    project = await repo.get(project_id=pid, org_id=org_id)

    if not project:
        raise HTTPException(status_code=404, detail="Not found")

    return {
        "id": str(project.id),
        "name": project.name,
        "status": project.status,
        "graph": project.graph,
    }


@app.get("/projects/{pid}/download")
@limiter.limit("5/minute")
async def download(pid: str):
    """Download project output as a ZIP archive."""
    folder = f"/generated/{pid}"

    if not os.path.isdir(folder):
        raise HTTPException(status_code=404, detail="No output")

    zipf = f"/generated/{pid}.zip"

    with zipfile.ZipFile(zipf, "w", zipfile.ZIP_DEFLATED) as z:
        for root, dirs, files in os.walk(folder):
            for file in files:
                fp = os.path.join(root, file)
                arc = fp.replace(folder + "/", "")
                z.write(fp, arc)

    return FileResponse(zipf, filename=f"{pid}.zip")
