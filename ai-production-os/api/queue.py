from fastapi import APIRouter, Depends
import redis
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from auth import get_current_user

router = APIRouter(prefix="/queue", tags=["queue"])

r = redis.Redis(
    host=os.getenv("REDIS_HOST", "redis"),
    port=6379,
    password=os.getenv("REDIS_PASSWORD"),
    decode_responses=True
)

@router.post("/{project_id}")
def enqueue(project_id: str, user: dict = Depends(get_current_user)):
    r.lpush("jobs", project_id)
    return {"ok": True, "queued": project_id}

@router.get("/stats")
def stats(user: dict = Depends(get_current_user)):
    return {
        "pending_jobs": r.llen("jobs")
    }
