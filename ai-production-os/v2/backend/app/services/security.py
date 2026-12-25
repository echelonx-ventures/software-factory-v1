from fastapi import Header, HTTPException
from jose import jwt, JWTError
from app.core.auth import SECRET_KEY, ALGORITHM

def get_current_user(authorization: str = Header(None)):
    if not authorization:
        raise HTTPException(status_code=401, detail="Missing token")

    token = authorization.replace("Bearer ", "").strip()

    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return {
            "id": payload.get("uid"),
            "email": payload.get("sub")
        }
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid token")
