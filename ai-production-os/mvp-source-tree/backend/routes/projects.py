from fastapi import APIRouter

router = APIRouter(prefix="/projects", tags=["projects"])

@router.post("")
def create_project():
    return {"ok": True}

@router.get("")
def list_projects():
    return []
