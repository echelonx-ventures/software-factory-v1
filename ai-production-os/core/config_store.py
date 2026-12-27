"""
Settings, plans and providers saved in the admin panel.

Settings and plans are kept in memory, because they are needed on almost every
request. Each API process reloads them every few seconds and right after it
saves a change. Providers hold credentials, so they are read when used.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_session_context
from platform_config.catalog import SETTING_DEFAULTS
from platform_config.crypto import decrypt_pii, encrypt_pii

logger = structlog.get_logger("config_store")

RELOAD_SECONDS = 10


@dataclass
class Plan:
    code: str
    name: str
    price_monthly: float
    currency: str
    builds: Optional[int]
    tokens_k: Optional[int]
    api_requests: Optional[int]
    features: List[str]
    is_public: bool
    is_default: bool

    @property
    def quotas(self) -> Dict[str, Optional[int]]:
        return {"builds": self.builds, "tokens_k": self.tokens_k, "api_requests": self.api_requests}


@dataclass
class Provider:
    id: str
    kind: str
    type: str
    name: str
    config: Dict[str, Any]
    secrets: Dict[str, str]
    enabled: bool


_settings: Dict[str, Any] = dict(SETTING_DEFAULTS)
_plans: List[Plan] = []


def setting(key: str) -> Any:
    return _settings[key]


def plans() -> List[Plan]:
    return _plans


def get_plan(code: Optional[str]) -> Plan:
    """The plan with this code, or the default plan if it doesn't exist (any more)."""
    if not _plans:
        raise RuntimeError("Plans have not been loaded from the database")
    by_code = next((p for p in _plans if p.code == code), None)
    return by_code or next((p for p in _plans if p.is_default), _plans[0])


async def reload(session: AsyncSession) -> None:
    global _settings, _plans
    saved = (await session.execute(text("SELECT key, value FROM platform_settings"))).fetchall()
    rows = (
        await session.execute(
            text(
                "SELECT code, name, price_monthly, currency, builds, tokens_k, api_requests, "
                "features, is_public, is_default FROM plans ORDER BY position, price_monthly"
            )
        )
    ).fetchall()
    _settings = {**SETTING_DEFAULTS, **{k: v for k, v in saved if k in SETTING_DEFAULTS and v is not None}}
    _plans = [Plan(r[0], r[1], float(r[2]), *r[3:]) for r in rows]


async def keep_reloading() -> None:
    while True:
        try:
            async with get_session_context() as session:
                await reload(session)
        except Exception as exc:  # keep the last known values during an outage
            logger.error("config_reload_failed", error=str(exc))
        await asyncio.sleep(RELOAD_SECONDS)


def seal(secrets: Dict[str, str]) -> str:
    return encrypt_pii(json.dumps(secrets))


async def load_providers(
    session: AsyncSession, kind: Optional[str] = None, *, enabled_only: bool = True
) -> List[Provider]:
    """Providers in the order they should be tried."""
    rows = await session.execute(
        text(
            "SELECT id, kind, type, name, config, secrets, enabled FROM providers "
            "WHERE (CAST(:kind AS TEXT) IS NULL OR kind = :kind) AND (enabled OR NOT :only) "
            "ORDER BY kind, position, created_at"
        ),
        {"kind": kind, "only": enabled_only},
    )
    return [
        Provider(str(r[0]), r[1], r[2], r[3], r[4], json.loads(decrypt_pii(r[5])), r[6]) for r in rows.fetchall()
    ]
