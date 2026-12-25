from pydantic import BaseModel
from typing import Optional

class ProjectCreate(BaseModel):
    name: str
    prompt: str

class ProjectUpdate(BaseModel):
    name: Optional[str] = None
    prompt: Optional[str] = None
    status: Optional[str] = None
    output: Optional[str] = None
