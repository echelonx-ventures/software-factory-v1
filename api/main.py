import os
import sys
from fastapi import FastAPI, Depends
from fastapi.responses import Response
from fastapi.middleware.cors import CORSMiddleware
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "ai-production-os"))
from auth import get_current_user

# Observability
from core.logging_config import LoggingMiddleware, get_logger
from core.metrics import PrometheusMiddleware
from core.trace import TraceMiddleware
from core.error_handler import setup_error_handling
from core.health import get_health_response

app = FastAPI()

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

limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# Observability middleware
app.add_middleware(TraceMiddleware)
app.add_middleware(LoggingMiddleware)
app.add_middleware(PrometheusMiddleware)

# Global error handler
setup_error_handling(app)

logger = get_logger("api-v2")


@app.get("/health")
@limiter.limit("20/minute")
def health():
    """Real health check with dependency verification."""
    return get_health_response()


@app.get("/metrics")
async def metrics_endpoint():
    """Prometheus metrics endpoint."""
    from prometheus_client import generate_latest, CONTENT_TYPE_LATEST
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/")
@limiter.limit("20/minute")
def root():
    logger.info("factory_v2_root")
    return {"status":"factory_v2_running"}


@app.get("/outputs")
@limiter.limit("20/minute")
def outputs(user: dict = Depends(get_current_user)):
    logger.info("outputs_accessed")
    return {"files": os.listdir("outputs")}
