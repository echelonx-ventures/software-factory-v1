
import os
import sys
from fastapi import FastAPI, Depends
from fastapi.responses import Response

from fastapi.middleware.cors import CORSMiddleware

from pydantic import BaseModel, Field

from typing import List, Optional

import json, os, uuid, datetime
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

# Observability
from core.logging_config import LoggingMiddleware, get_logger
from core.metrics import PrometheusMiddleware
from core.trace import TraceMiddleware
from core.error_handler import setup_error_handling
from core.health import get_health_response

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "ai-production-os"))
from auth import get_current_user

app = FastAPI(title="Factory Scheduler")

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

# Global error handler
setup_error_handling(app)

logger = get_logger("v3-scheduler")

BASE = os.path.expanduser("~/projects/software-factory-v1")

QUEUE_DIR = os.path.join(BASE, "queue")

LOG_DIR = os.path.join(BASE, "logs")

os.makedirs(QUEUE_DIR, exist_ok=True)

os.makedirs(LOG_DIR, exist_ok=True)

MODELS = [

    "phi4",

    "qwen3-coder-next",

    "codestral",

    "deepseek-coder:6.7b",

    "gemma4",

    "llama3:8b"

]

MODULE_LIBRARY = {

    "saas": [

        "planner",

        "database",

        "backend",

        "frontend",

        "payments",

        "notifications",

        "qa",

        "deploy"

    ],

    "mobile_app": [

        "planner",

        "backend",

        "database",

        "mobile_ui",

        "qa",

        "deploy"

    ],

    "landing_page": [

        "planner",

        "frontend",

        "copywriting",

        "seo",

        "qa",

        "deploy"

    ],

    "automation": [

        "planner",

        "workflow_engine",

        "backend",

        "notifications",

        "qa"

    ],

    "default": [

        "planner",

        "backend",

        "frontend",

        "qa"

    ]

}

MODEL_RECOMMEND = {

    "planner": "phi4",

    "database": "deepseek-coder:6.7b",

    "backend": "codestral",

    "frontend": "qwen3-coder-next",

    "mobile_ui": "qwen3-coder-next",

    "copywriting": "gemma4",

    "seo": "gemma4",

    "payments": "codestral",

    "notifications": "codestral",

    "workflow_engine": "codestral",

    "qa": "llama3:8b",

    "deploy": "phi4"

}

class AnalyzeReq(BaseModel):

    prompt: str = Field(..., max_length=5000)

class JobItem(BaseModel):

    seq: int

    module: str = Field(..., max_length=128)

    model: str = Field(..., max_length=128)

    enabled: bool = True

class ScheduleReq(BaseModel):

    project_name: str = Field(..., max_length=256)

    run_mode: str = Field(..., max_length=64)

    run_at: Optional[str] = None

    prompt: str = Field(..., max_length=5000)

    jobs: List[JobItem]

def detect_type(prompt: str):

    p = prompt.lower()

    if any(x in p for x in ["saas", "crm", "booking", "marketplace"]):

        return "saas"

    if any(x in p for x in ["android", "ios", "mobile"]):

        return "mobile_app"

    if any(x in p for x in ["landing", "sales page", "hero page"]):

        return "landing_page"

    if any(x in p for x in ["automation", "bot", "workflow"]):

        return "automation"

    return "default"

@app.get("/")

@limiter.limit("20/minute")
def root():

    logger.info("root_accessed")
    return {"status":"scheduler_running"}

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

@app.get("/meta")

@limiter.limit("20/minute")
def meta(user: dict = Depends(get_current_user)):

    return {

        "models": MODELS,

        "types": list(MODULE_LIBRARY.keys())

    }

@app.post("/analyze")

@limiter.limit("5/minute")
def analyze(req: AnalyzeReq, user: dict = Depends(get_current_user)):

    ptype = detect_type(req.prompt)

    modules = MODULE_LIBRARY.get(ptype, MODULE_LIBRARY["default"])

    rows = []

    seq = 1

    for mod in modules:

        rows.append({

            "seq": seq,

            "module": mod,

            "model": MODEL_RECOMMEND.get(mod, "phi4"),

            "enabled": True

        })

        seq += 1

    return {

        "project_type": ptype,

        "jobs": rows

    }

@app.post("/schedule")

@limiter.limit("5/minute")
def schedule(req: ScheduleReq, user: dict = Depends(get_current_user)):

    jid = str(uuid.uuid4())[:8]

    payload = {

        "id": jid,

        "project_name": req.project_name,

        "run_mode": req.run_mode,

        "run_at": req.run_at,

        "prompt": req.prompt,

        "jobs": [x.dict() for x in req.jobs],

        "status": "queued",

        "created_at": str(datetime.datetime.utcnow())

    }

    path = os.path.join(QUEUE_DIR, f"{jid}.json")

    with open(path, "w") as f:

        json.dump(payload, f, indent=2)

    with open(os.path.join(LOG_DIR, "events.log"), "a") as f:

        f.write(f"QUEUED {jid} {req.project_name}\n")

    logger.info("job_scheduled", job_id=jid, project=req.project_name)

    return {

        "queued": True,

        "job_id": jid,

    }

@app.get("/queue")

@limiter.limit("20/minute")
def queue(user: dict = Depends(get_current_user)):

    out = []

    for x in sorted(os.listdir(QUEUE_DIR)):

        if x.endswith(".json"):

            out.append(x)

    return {"files": out}
