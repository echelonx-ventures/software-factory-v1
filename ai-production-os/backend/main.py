import os
import sys
from fastapi import FastAPI, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, Field
import uuid
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from auth import get_current_user

# Observability
from core.logging_config import LoggingMiddleware, get_logger
from core.metrics import PrometheusMiddleware
from core.trace import TraceMiddleware
from core.error_handler import setup_error_handling
from core.health import get_health_response

# Production database layer
from core.database import get_db_session, health_check, close_engine
from core.repositories import ProjectRepository
from core.audit import AuditLogger
from sqlalchemy.ext.asyncio import AsyncSession

app = FastAPI(title="AI Production Core V1")

limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

_origins = os.environ.get(
    "CORS_ORIGINS", "http://localhost:3000,http://localhost:5000"
).split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Observability middleware
app.add_middleware(TraceMiddleware)
app.add_middleware(LoggingMiddleware)
app.add_middleware(PrometheusMiddleware)

# Global error handler
setup_error_handling(app)

logger = get_logger("ai-production-os-backend")


@app.on_event("shutdown")
async def shutdown_event():
    await close_engine()


class ProjectIn(BaseModel):
    name: str = Field(..., max_length=256)
    prompt: str = Field(..., max_length=5000)
    org_id: str = "default"
    user_id: str = "default"


@app.get("/health")
@limiter.limit("20/minute")
async def health():
    """Real health check — verifies PostgreSQL connectivity."""
    return await health_check()


@app.get("/metrics")
async def metrics_endpoint():
    """Prometheus metrics endpoint."""
    from prometheus_client import generate_latest, CONTENT_TYPE_LATEST
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/projects")
@limiter.limit("20/minute")
async def list_projects(
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
):
    """List projects with multi-tenant org_id filtering."""
    org_id = user.get("org_id", "default")
    user_id = user.get("id", "default")

    repo = ProjectRepository(session)
    projects = await repo.list(org_id=org_id, user_id=user_id)
    return [
        {
            "id": str(p.id),
            "name": p.name,
            "status": p.status,
            "created_at": str(p.created_at),
        }
        for p in projects
    ]


@app.post("/projects")
@limiter.limit("5/minute")
async def create_project(
    data: ProjectIn,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
):
    """Create a project using the unified production schema."""
    org_id = user.get("org_id", data.org_id)
    user_id = user.get("id", data.user_id)

    repo = ProjectRepository(session)
    project = await repo.create(
        org_id=org_id,
        user_id=user_id,
        name=data.name,
        prompt=data.prompt,
    )

    # Audit log the creation
    audit = AuditLogger(session)
    await audit.log_create(
        resource_type="project",
        resource_id=str(project.id),
        org_id=org_id,
        user_id=user_id,
        details={"name": project.name},
    )

    logger.info("project_created", project_id=str(project.id), org_id=org_id)
    return {"id": str(project.id), "status": project.status}
