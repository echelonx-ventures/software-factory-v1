
from fastapi import APIRouter, Depends, HTTPException

from sqlalchemy.orm import Session

from app.core.db import get_db

from app.models.project import Project

from app.schemas.project import ProjectCreate, ProjectUpdate

from app.services.security import get_current_user

from app.services.queue import enqueue_project

router = APIRouter(prefix="/projects", tags=["projects"])

@router.get("")

def list_projects(

    user = Depends(get_current_user),

    db: Session = Depends(get_db)

):

    rows = (

        db.query(Project)

        .filter(Project.user_id == user["id"])

        .order_by(Project.id.desc())

        .all()

    )

    return [

        {

            "id": r.id,

            "name": r.name,

            "prompt": r.prompt,

            "status": r.status,

            "output": r.output,

            "created_at": str(r.created_at)

        }

        for r in rows

    ]

@router.post("")

def create_project(

    payload: ProjectCreate,

    user = Depends(get_current_user),

    db: Session = Depends(get_db)

):

    row = Project(

        user_id=user["id"],

        name=payload.name,

        prompt=payload.prompt,

        status="queued",

        output=""

    )

    db.add(row)

    db.commit()

    db.refresh(row)

    enqueue_project(row.id)

    return {

        "message": "created",

        "id": row.id,

        "status": "queued"

    }

@router.get("/{project_id}")

def get_project(

    project_id: int,

    user = Depends(get_current_user),

    db: Session = Depends(get_db)

):

    row = (

        db.query(Project)

        .filter(

            Project.id == project_id,

            Project.user_id == user["id"]

        )

        .first()

    )

    if not row:

        raise HTTPException(status_code=404, detail="Project not found")

    return {

        "id": row.id,

        "name": row.name,

        "prompt": row.prompt,

        "status": row.status,

        "output": row.output,

        "created_at": str(row.created_at)

    }

@router.put("/{project_id}")

def update_project(

    project_id: int,

    payload: ProjectUpdate,

    user = Depends(get_current_user),

    db: Session = Depends(get_db)

):

    row = (

        db.query(Project)

        .filter(

            Project.id == project_id,

            Project.user_id == user["id"]

        )

        .first()

    )

    if not row:

        raise HTTPException(status_code=404, detail="Project not found")

    data = payload.model_dump(exclude_unset=True)

    for key, value in data.items():

        setattr(row, key, value)

    db.commit()

    db.refresh(row)

    return {"message": "updated", "id": row.id}

@router.delete("/{project_id}")

def delete_project(

    project_id: int,

    user = Depends(get_current_user),

    db: Session = Depends(get_db)

):

    row = (

        db.query(Project)

        .filter(

            Project.id == project_id,

            Project.user_id == user["id"]

        )

        .first()

    )

    if not row:

        raise HTTPException(status_code=404, detail="Project not found")

    db.delete(row)

    db.commit()

    return {"message": "deleted", "id": project_id}

