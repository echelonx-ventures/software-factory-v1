from fastapi import APIRouter
from pydantic import BaseModel
import uuid
import json
import os
from pathlib import Path

router = APIRouter(prefix="/builds", tags=["builds"])

QUEUE_FILE = "generated/local_queue.json"

class BuildRequest(BaseModel):
    name: str
    prompt: str

def push_job(job):
    path = Path(QUEUE_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)

    jobs = []
    if path.exists():
        jobs = json.loads(path.read_text())

    jobs.append(job)
    path.write_text(json.dumps(jobs, indent=2))

@router.post("")
def create_build(payload: BuildRequest):
    build_id = str(uuid.uuid4())

    job = {
        "id": build_id,
        "name": payload.name,
        "prompt": payload.prompt,
        "status": "queued"
    }

    push_job(job)

    return {
        "ok": True,
        "build_id": build_id,
        "status": "queued"
    }
