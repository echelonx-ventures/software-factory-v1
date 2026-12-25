
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, func

from app.core.db import Base

class Project(Base):

    __tablename__ = "projects"

    id = Column(Integer, primary_key=True, index=True)

    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)

    name = Column(String, nullable=False)

    prompt = Column(Text, nullable=False)

    status = Column(String, default="queued")

    output = Column(Text, default="")

    created_at = Column(DateTime, server_default=func.now())

