from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="AI Production OS")

jobs = []

class Job(BaseModel):
    project_name: str
    prompt: str
    priority: int = 5

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/jobs")
def list_jobs():
    return jobs

@app.post("/jobs")
def create_job(job: Job):
    item = job.dict()
    item["status"] = "queued"
    jobs.append(item)
    return item
