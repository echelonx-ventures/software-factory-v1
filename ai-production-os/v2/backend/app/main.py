from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.db import Base, engine
from app.routes.auth import router as auth_router
from app.routes.projects import router as project_router

Base.metadata.create_all(bind=engine)

app = FastAPI(title="AI Production OS")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(project_router)

@app.get("/health")
def health():
    return {"status":"ok","version":"cors-fixed"}
