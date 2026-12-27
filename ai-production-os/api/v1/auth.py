"""
Authentication API v1: the real auth routes, mounted under /api/v1/auth.
"""

from __future__ import annotations

from fastapi import APIRouter

from api.auth_endpoints import router as auth_router

router = APIRouter()
router.include_router(auth_router)
