from fastapi import FastAPI
from routes.projects import router as project_router

app = FastAPI(title="AI Production OS")
app.include_router(project_router)

@app.get("/")
def health():
    return {"ok": True}
