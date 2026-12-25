
from fastapi import APIRouter, Depends, HTTPException

from sqlalchemy.orm import Session

from app.core.db import get_db

from app.core.auth import hash_password, verify_password, create_token

from app.models.user import User

from app.schemas.user import SignupIn, LoginIn

router = APIRouter(prefix="/auth", tags=["auth"])

@router.post("/signup")

def signup(payload: SignupIn, db: Session = Depends(get_db)):

    existing = db.query(User).filter(User.email == payload.email).first()

    if existing:

        raise HTTPException(status_code=400, detail="Email already exists")

    user = User(

        email=payload.email,

        password_hash=hash_password(payload.password)

    )

    db.add(user)

    db.commit()

    db.refresh(user)

    return {"message":"user_created","id":user.id}

@router.post("/login")

def login(payload: LoginIn, db: Session = Depends(get_db)):

    user = db.query(User).filter(User.email == payload.email).first()

    if not user or not verify_password(payload.password, user.password_hash):

        raise HTTPException(status_code=401, detail="Invalid credentials")

    token = create_token({"sub": user.email, "uid": user.id})

    return {

        "access_token": token,

        "token_type": "bearer"

    }

