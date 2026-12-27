"""
API v1 - Version 1 Router Package for AI Production OS.

All v1 endpoints are grouped under /api/v1/.

Sub-routers:
- projects    : /api/v1/projects
- auth        : /api/v1/auth
- dashboard   : /api/v1/dashboard
- qa          : /api/v1/qa
- cost        : /api/v1/cost
- audit       : /api/v1/audit
- billing     : /api/v1/billing
- teams       : /api/v1/teams
"""

from __future__ import annotations

from fastapi import APIRouter

from api.v1.projects import router as projects_router
from api.v1.auth import router as auth_router
from api.v1.dashboard import router as dashboard_router
from api.v1.qa import router as qa_router
from api.v1.cost import router as cost_router
from api.v1.audit import router as audit_router
from api.v1.billing import router as billing_router
from api.v1.teams import router as teams_router
from api.v1.admin import router as admin_router
from api.v1.payments import router as payments_router
from api.v1.site import router as site_router

# Create the v1 aggregation router
router = APIRouter()

# Include all sub-routers
router.include_router(projects_router)
router.include_router(auth_router)
router.include_router(dashboard_router)
router.include_router(qa_router)
router.include_router(cost_router)
router.include_router(audit_router)
router.include_router(billing_router)
router.include_router(teams_router)
router.include_router(admin_router)
router.include_router(site_router)
router.include_router(payments_router)
