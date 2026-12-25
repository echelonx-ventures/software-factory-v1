from fastapi import APIRouter
import json
from pathlib import Path

router = APIRouter(prefix="/jobs", tags=["jobs"])

QUEUE = Path("generated/local_queue.json")

@router.get("")
def list_jobs():
    if not QUEUE.exists():
        return []
    return json.loads(QUEUE.read_text())
