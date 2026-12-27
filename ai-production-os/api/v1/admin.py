"""
Admin panel API: providers, settings, plans and organizations.

Everything needs the platform admin role except ``/admin/setup``, which grants
it once, to the person who knows the server's setup code.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets as token_utils
import uuid
from datetime import date
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from core import config_store, invoicing, subscriptions
from core.config_store import Provider, load_providers, seal
from core.database import get_db_session
from core.rbac import platform_admin_exists, require_platform_admin
from platform_config import ai, mail, payments, signin, storage
from platform_config.tax import Rule
from platform_config.catalog import PROVIDER_KINDS, SETTING_GROUPS, SETTINGS, check_settings, clean_provider, clean_value

router = APIRouter(prefix="/admin", tags=["v1-admin"])
admin = APIRouter(dependencies=[Depends(require_platform_admin)])

SIGN_IN_CALLBACK = "/api/auth/oauth/callback"
PAYMENT_WEBHOOK = "/api/payments/webhook"


async def _audit(session: AsyncSession, user: dict, action: str, type_: str, details: Dict[str, Any]) -> None:
    await session.execute(
        text(
            "INSERT INTO audit_logs (user_id, action, resource_type, details) "
            "VALUES (:uid, :action, :type, :details)"
        ),
        {"uid": uuid.UUID(user["user_id"]), "action": action, "type": type_, "details": json.dumps(details)},
    )


# -- First-time setup ---------------------------------------------------------


class SetupRequest(BaseModel):
    code: str
    public_url: str


@router.post("/setup")
async def setup(
    req: SetupRequest,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """Make the signed-in user the first platform admin."""
    expected = os.environ.get("SETUP_CODE", "")
    if not expected or not token_utils.compare_digest(req.code.strip().encode(), expected.encode()):
        raise HTTPException(status_code=403, detail="That setup code is not correct")
    await session.execute(text("SELECT pg_advisory_xact_lock(7301)"))  # one setup at a time
    if await platform_admin_exists(session):
        raise HTTPException(status_code=409, detail="Setup has already been completed")
    await session.execute(
        text("UPDATE users SET role = 'platform_admin' WHERE id = :uid"), {"uid": uuid.UUID(user["user_id"])}
    )
    await _save_settings(session, {"public_url": req.public_url})
    await _audit(session, user, "setup_completed", "platform", {})
    await session.commit()
    await config_store.reload(session)
    return {"ok": True}


# -- Providers ----------------------------------------------------------------


class ProviderRequest(BaseModel):
    kind: str
    type: str
    name: str = Field(..., min_length=1, max_length=80)
    values: Dict[str, Any]
    enabled: bool = True


class ProviderUpdate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    values: Dict[str, Any]
    enabled: bool = True


class ModelsRequest(BaseModel):
    type: str
    values: Dict[str, Any]
    provider_id: Optional[uuid.UUID] = None


class OrderRequest(BaseModel):
    ids: List[uuid.UUID]


async def _provider(session: AsyncSession, provider_id: uuid.UUID) -> Provider:
    found = next(
        (p for p in await load_providers(session, enabled_only=False) if p.id == str(provider_id)), None
    )
    if found is None:
        raise HTTPException(status_code=404, detail="Provider not found")
    return found


@admin.get("/catalog")
async def catalog() -> Dict[str, Any]:
    """Describes every provider type and setting, for building the forms."""
    public_url = config_store.setting("public_url")
    return {
        "provider_kinds": PROVIDER_KINDS,
        "setting_groups": SETTING_GROUPS,
        "sign_in_callback": f"{public_url}{SIGN_IN_CALLBACK}" if public_url else None,
        "payment_webhook": f"{public_url}{PAYMENT_WEBHOOK}" if public_url else None,
    }


@admin.get("/providers")
async def list_providers(session: AsyncSession = Depends(get_db_session)) -> List[Dict[str, Any]]:
    tests = {
        str(r[0]): (r[1], r[2])
        for r in (await session.execute(text("SELECT id, tested_at, test_error FROM providers"))).fetchall()
    }
    return [
        {
            "id": p.id, "kind": p.kind, "type": p.type, "name": p.name, "enabled": p.enabled,
            "values": p.config,
            "saved_secrets": sorted(p.secrets),  # which ones are set, never their values
            "tested_at": tests[p.id][0].isoformat() if tests[p.id][0] else None,
            "test_error": tests[p.id][1],
        }
        for p in await load_providers(session, enabled_only=False)
    ]


@admin.post("/providers", status_code=201)
async def add_provider(
    req: ProviderRequest,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    config, secrets = clean_provider(req.kind, req.type, req.values)
    row = await session.execute(
        text(
            "INSERT INTO providers (kind, type, name, config, secrets, enabled, position) VALUES "
            "(:kind, :type, :name, :config, :secrets, :enabled, "
            " (SELECT COALESCE(MAX(position), 0) + 1 FROM providers WHERE kind = :kind)) RETURNING id"
        ),
        {
            "kind": req.kind, "type": req.type, "name": req.name.strip(), "enabled": req.enabled,
            "config": json.dumps(config), "secrets": seal(secrets),
        },
    )
    provider_id = str(row.scalar_one())
    await _audit(session, user, "provider_added", "provider", {"id": provider_id, "name": req.name})
    await session.commit()
    return {"id": provider_id}


@admin.put("/providers/order")
async def order_providers(req: OrderRequest, session: AsyncSession = Depends(get_db_session)) -> Dict[str, Any]:
    for position, provider_id in enumerate(req.ids, start=1):
        await session.execute(
            text("UPDATE providers SET position = :position WHERE id = :id"),
            {"position": position, "id": provider_id},
        )
    await session.commit()
    return {"ok": True}


@admin.put("/providers/{provider_id}")
async def update_provider(
    provider_id: uuid.UUID,
    req: ProviderUpdate,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    current = await _provider(session, provider_id)
    config, secrets = clean_provider(
        current.kind, current.type, req.values, saved=(current.config, current.secrets)
    )
    await session.execute(
        text(
            "UPDATE providers SET name = :name, config = :config, secrets = :secrets, enabled = :enabled, "
            "tested_at = NULL, test_error = NULL, updated_at = NOW() WHERE id = :id"
        ),
        {
            "id": provider_id, "name": req.name.strip(), "config": json.dumps(config),
            "secrets": seal(secrets), "enabled": req.enabled,
        },
    )
    await _audit(session, user, "provider_updated", "provider", {"id": str(provider_id), "name": req.name})
    await session.commit()
    return {"id": str(provider_id)}


@admin.delete("/providers/{provider_id}")
async def delete_provider(
    provider_id: uuid.UUID,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    current = await _provider(session, provider_id)
    used = await session.execute(
        text("SELECT 1 FROM subscriptions WHERE provider_id = :id LIMIT 1"), {"id": provider_id}
    )
    if used.first():
        raise ValueError(
            "Customers have paid through this provider, so it is needed to follow and cancel their "
            "subscriptions. Turn it off instead: then nobody new can choose it"
        )
    await session.execute(text("DELETE FROM providers WHERE id = :id"), {"id": provider_id})
    await _audit(session, user, "provider_deleted", "provider", {"id": current.id, "name": current.name})
    await session.commit()
    return {"ok": True}


@admin.post("/providers/models")
async def list_models(req: ModelsRequest, session: AsyncSession = Depends(get_db_session)) -> Dict[str, Any]:
    """Models offered by an AI provider whose form is still being filled in."""
    current = await _provider(session, req.provider_id) if req.provider_id else None
    values = {**req.values, "model": req.values.get("model") or "-"}
    config, secrets = clean_provider(
        "ai", req.type, values, saved=(current.config, current.secrets) if current else None
    )
    try:
        models = await asyncio.to_thread(ai.create_client(req.type, "", config, secrets).models)
    except ai.LLMError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"models": models}


@admin.post("/providers/{provider_id}/test")
async def test_provider(
    provider_id: uuid.UUID,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """Use the provider for real and record whether it worked."""
    p = await _provider(session, provider_id)
    error: Optional[str] = None
    message = ""
    try:
        if p.kind == "ai":
            client = ai.create_client(p.type, p.name, {**p.config, "timeout_seconds": 90}, p.secrets)
            reply = await asyncio.to_thread(client.chat, "You are a connection test.", "Reply with the word OK.")
            message = f"{p.config['model']} answered in {reply.duration_ms / 1000:.1f} seconds."
        elif p.kind == "email":
            email = (
                await session.execute(
                    text("SELECT email FROM users WHERE id = :uid"), {"uid": uuid.UUID(user["user_id"])}
                )
            ).scalar_one()
            name = config_store.setting("site_name")
            await asyncio.to_thread(
                mail.send, p.config, p.secrets, sender_name=name, to=email,
                subject=f"{name}: test email", body="Your email provider works.\n",
            )
            message = f"Test email sent to {email}. Check that it arrived."
        elif p.kind == "payment":
            if p.type == payments.MANUAL:
                message = "Customers will see your instructions."
            else:
                message = await payments.create_client(p.type, p.config, p.secrets).check()
        elif p.kind == "backup":
            message = await asyncio.to_thread(lambda: storage.S3Storage(p.config, p.secrets).check())
        else:
            message = await signin.check(p.type, p.config, p.secrets)
    except (ai.LLMError, mail.MailError, payments.PaymentError, signin.SignInError, storage.StorageError) as exc:
        error = str(exc)
    await session.execute(
        text("UPDATE providers SET tested_at = NOW(), test_error = :error WHERE id = :id"),
        {"error": error, "id": provider_id},
    )
    await session.commit()
    return {"ok": error is None, "message": error or message}


# -- Settings -----------------------------------------------------------------


async def _save_settings(session: AsyncSession, values: Dict[str, Any]) -> None:
    unknown = values.keys() - SETTINGS.keys()
    if unknown:
        raise ValueError(f"Unknown setting: {', '.join(sorted(unknown))}")
    cleaned = {key: clean_value(SETTINGS[key], value) for key, value in values.items()}
    check_settings({**{key: config_store.setting(key) for key in SETTINGS}, **cleaned})
    for key, value in cleaned.items():
        await session.execute(
            text(
                "INSERT INTO platform_settings (key, value) VALUES (:key, :value) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()"
            ),
            {"key": key, "value": json.dumps(value)},
        )


@admin.get("/settings")
async def get_settings() -> Dict[str, Any]:
    return {key: config_store.setting(key) for key in SETTINGS}


@admin.put("/settings")
async def put_settings(
    values: Dict[str, Any],
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    await _save_settings(session, values)
    await _audit(session, user, "settings_updated", "platform", {"keys": sorted(values)})
    await session.commit()
    await config_store.reload(session)
    return await get_settings()


# -- Plans --------------------------------------------------------------------


class PlanRequest(BaseModel):
    code: str = Field(..., pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")
    name: str = Field(..., min_length=1, max_length=80)
    price_monthly: float = Field(0, ge=0, le=10_000_000)
    currency: str = Field("USD", pattern=r"^[A-Z]{3}$")
    builds: Optional[int] = Field(None, ge=0, le=1_000_000_000)
    tokens_k: Optional[int] = Field(None, ge=0, le=1_000_000_000)
    api_requests: Optional[int] = Field(None, ge=0, le=1_000_000_000)
    features: List[str] = Field(default_factory=list, max_length=20)
    is_public: bool = True
    is_default: bool = False


@admin.get("/plans")
async def list_plans(session: AsyncSession = Depends(get_db_session)) -> List[Dict[str, Any]]:
    await config_store.reload(session)
    return [vars(p) for p in config_store.plans()]


@admin.put("/plans")
async def replace_plans(
    plans: List[PlanRequest],
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> List[Dict[str, Any]]:
    """Save the whole list of plans, in display order."""
    codes = [p.code for p in plans]
    if len(set(codes)) != len(codes):
        raise ValueError("Two plans have the same code")
    if sum(p.is_default for p in plans) != 1:
        raise ValueError("Exactly one plan must be the one new customers start on")
    in_use = (
        await session.execute(text("SELECT DISTINCT plan FROM organizations WHERE NOT (plan = ANY(:codes))"), {"codes": codes})
    ).scalars().all()
    if in_use:
        raise ValueError(f"Customers are still on: {', '.join(in_use)}. Move them to another plan first")
    await session.execute(text("DELETE FROM plans"))
    for position, plan in enumerate(plans, start=1):
        values = plan.model_dump()
        values["features"] = json.dumps([re.sub(r"\s+", " ", f).strip() for f in plan.features if f.strip()])
        await session.execute(
            text(
                "INSERT INTO plans (code, name, price_monthly, currency, builds, tokens_k, api_requests, "
                "features, is_public, is_default, position) VALUES (:code, :name, :price_monthly, :currency, "
                ":builds, :tokens_k, :api_requests, :features, :is_public, :is_default, :position)"
            ),
            {**values, "position": position},
        )
    await _audit(session, user, "plans_updated", "platform", {"codes": codes})
    await session.commit()
    return await list_plans(session)


# -- Organizations ------------------------------------------------------------


@admin.get("/organizations")
async def list_organizations(
    search: str = Query("", max_length=200),
    limit: int = Query(50, ge=1, le=200),
    session: AsyncSession = Depends(get_db_session),
) -> List[Dict[str, Any]]:
    """Newest organizations, optionally matching a name or the owner's email."""
    rows = await session.execute(
        text(
            "SELECT o.id, o.name, o.plan, o.created_at, u.email, "
            "(SELECT COUNT(*) FROM billing_events b WHERE b.org_id = o.id AND b.event_type = 'build' "
            " AND b.created_at >= date_trunc('month', NOW())) "
            "FROM organizations o LEFT JOIN users u ON u.id = o.owner_id "
            "WHERE strpos(lower(o.name), lower(:search)) > 0 OR strpos(lower(coalesce(u.email, '')), lower(:search)) > 0 "
            "ORDER BY o.created_at DESC LIMIT :limit"
        ),
        {"search": search, "limit": limit},
    )
    return [
        {"id": str(r[0]), "name": r[1], "plan": r[2], "created_at": r[3].isoformat(), "owner_email": r[4],
         "builds_this_month": r[5]}
        for r in rows.fetchall()
    ]


# -- Manual payments -----------------------------------------------------------


@admin.get("/manual-payments")
async def manual_payments(session: AsyncSession = Depends(get_db_session)) -> List[Dict[str, Any]]:
    """Subscriptions paid outside the website, the ones needing attention first."""
    rows = await session.execute(
        text(
            "SELECT s.id, o.name, u.email, s.plan, s.amount, s.currency, s.status, s.period_end, s.created_at "
            "FROM subscriptions s JOIN providers p ON p.id = s.provider_id JOIN organizations o ON o.id = s.org_id "
            "LEFT JOIN users u ON u.id = s.created_by "
            "WHERE p.type = 'manual' AND s.status <> 'ended' AND NOT s.superseded "
            "ORDER BY s.period_end NULLS FIRST, s.created_at"
        )
    )
    return [
        {
            "id": str(r[0]), "reference": subscriptions.reference(r[0]), "organization": r[1], "email": r[2],
            "plan": r[3], "amount": float(r[4]), "currency": r[5], "status": r[6],
            "period_end": r[7].isoformat() if r[7] else None, "created_at": r[8].isoformat(),
        }
        for r in rows.fetchall()
    ]


@admin.post("/manual-payments/{subscription_id}/record")
async def record_payment(
    subscription_id: uuid.UUID,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> List[Dict[str, Any]]:
    """Confirm that one month was paid."""
    sub = await subscriptions.get(session, subscription_id)
    await _audit(session, user, "payment_recorded", "subscription", {"id": str(sub.id), "amount": float(sub.amount)})
    await subscriptions.record_manual_payment(session, sub)
    return await manual_payments(session)


# -- Tax and invoices -----------------------------------------------------------


class Tax(BaseModel):
    name: str
    percent: str


class TaxRule(BaseModel):
    country: str = ""
    region: str = ""
    taxes: List[Tax] = Field(default_factory=list, max_length=5)
    reverse_charge: bool = False
    note: str = ""


@admin.get("/tax-rules")
async def list_tax_rules(session: AsyncSession = Depends(get_db_session)) -> List[Dict[str, Any]]:
    return [vars(r) for r in await invoicing.load_rules(session)]


@admin.put("/tax-rules")
async def replace_tax_rules(
    rules: List[TaxRule],
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> List[Dict[str, Any]]:
    """Save the whole list of rules. The most specific one for a customer's place applies."""
    if len(rules) > 500:
        raise ValueError("There can be at most 500 rules")
    await invoicing.save_rules(session, [Rule(**r.model_dump()) for r in rules])
    await _audit(session, user, "tax_rules_updated", "platform", {"rules": [r.model_dump() for r in rules]})
    await session.commit()
    return await list_tax_rules(session)


@admin.get("/invoices")
async def list_invoices(
    first: date, last: date, session: AsyncSession = Depends(get_db_session)
) -> List[Dict[str, Any]]:
    return [invoicing.show(r) for r in await invoicing.list_invoices(session, first, last)]


@admin.get("/invoices.csv")
async def export_invoices(first: date, last: date, session: AsyncSession = Depends(get_db_session)) -> Response:
    """For the accountant, or a tax return."""
    content = invoicing.to_csv(await invoicing.list_invoices(session, first, last))
    return Response(
        "\ufeff" + content,  # tells Excel that this is UTF-8
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="invoices-{first}-to-{last}.csv"'},
    )


@admin.get("/invoices/{invoice_id}")
async def get_invoice(invoice_id: uuid.UUID, session: AsyncSession = Depends(get_db_session)) -> Dict[str, Any]:
    return invoicing.show(await invoicing.get_invoice(session, invoice_id))


# -- Backups ------------------------------------------------------------------
# Made by the backup service (backup/backup.py), which looks for requests here.


@admin.get("/backups")
async def list_backups(session: AsyncSession = Depends(get_db_session)) -> List[Dict[str, Any]]:
    rows = await session.execute(
        text(
            "SELECT id, status, file_name, size, copies, error, created_at, finished_at FROM backups "
            "ORDER BY created_at DESC LIMIT 30"
        )
    )
    return [
        {
            "id": str(r[0]), "status": r[1], "file_name": r[2], "size": r[3], "copies": r[4], "error": r[5],
            "created_at": r[6].isoformat(), "finished_at": r[7].isoformat() if r[7] else None,
        }
        for r in rows.fetchall()
    ]


@admin.post("/backups", status_code=202)
async def request_backup(
    user: dict = Depends(get_current_user), session: AsyncSession = Depends(get_db_session)
) -> List[Dict[str, Any]]:
    """Ask for a backup now, unless one is already waiting."""
    await session.execute(
        text(
            "INSERT INTO backups (status) SELECT 'requested' "
            "WHERE NOT EXISTS (SELECT 1 FROM backups WHERE status = 'requested')"
        )
    )
    await _audit(session, user, "backup_requested", "platform", {})
    await session.commit()
    return await list_backups(session)


router.include_router(admin)
