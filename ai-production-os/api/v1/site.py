"""What the website needs before anyone signs in. Contains nothing secret."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from core.config_store import load_providers, plans, setting
from core.database import get_db_session
from core.rbac import platform_admin_exists

router = APIRouter(prefix="/site", tags=["v1-site"])

PUBLIC_SETTINGS = (
    "site_name", "headline", "tagline", "public_url", "support_email", "signup_enabled", "password_min_length",
    "legal_published",
)


@router.get("")
async def site(session: AsyncSession = Depends(get_db_session)) -> Dict[str, Any]:
    return {
        **{key: setting(key) for key in PUBLIC_SETTINGS},
        "setup_required": not await platform_admin_exists(session),
        "sign_in_providers": [{"id": p.id, "name": p.name} for p in await load_providers(session, "signin")],
        "plans": [
            {
                "code": p.code, "name": p.name, "price_monthly": p.price_monthly, "currency": p.currency,
                "builds": p.builds, "features": p.features, "is_default": p.is_default,
            }
            for p in plans() if p.is_public
        ],
    }


LEGAL_PAGES = {"terms": "Terms of Service", "privacy": "Privacy Policy", "refunds": "Refund Policy"}


@router.get("/legal/{page}")
async def legal_page(page: str) -> Dict[str, Any]:
    if page not in LEGAL_PAGES or not setting("legal_published"):
        raise HTTPException(status_code=404, detail="Page not found")
    body = setting({"terms": "terms_text", "privacy": "privacy_text", "refunds": "refund_text"}[page])
    for name in ("site_name", "business_name", "business_address", "governing_law", "support_email"):
        body = body.replace("{" + name + "}", str(setting(name) or ""))
    return {"title": LEGAL_PAGES[page], "text": body}
