"""Tax rules, customers' billing details, and the invoices for their payments."""

from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.config_store import Plan, get_plan, plans, setting
from platform_config import tax
from platform_config.places import COUNTRIES, region_name
from platform_config.tax import Details, Rule


# -- Rules --------------------------------------------------------------------


async def load_rules(session: AsyncSession) -> List[Rule]:
    rows = await session.execute(
        text("SELECT country, region, taxes, reverse_charge, note FROM tax_rules ORDER BY position")
    )
    return [Rule(*r) for r in rows.fetchall()]


async def save_rules(session: AsyncSession, rules: List[Rule]) -> None:
    """Replace all rules. Existing subscriptions keep what they were bought with."""
    rules = [tax.clean_rule(r) for r in rules]
    places = [(r.country, r.region.casefold()) for r in rules]
    if len(set(places)) != len(places):
        raise ValueError("Two rules are for the same place")
    await session.execute(text("DELETE FROM tax_rules"))
    for position, rule in enumerate(rules):
        await session.execute(
            text(
                "INSERT INTO tax_rules (country, region, taxes, reverse_charge, note, position) "
                "VALUES (:country, :region, :taxes, :reverse_charge, :note, :position)"
            ),
            {**vars(rule), "taxes": json.dumps(rule.taxes), "position": position},
        )


# -- Customers ----------------------------------------------------------------


async def get_details(session: AsyncSession, org_id: Any) -> Optional[Details]:
    row = (
        await session.execute(
            text("SELECT name, address, country, region, tax_number FROM billing_details WHERE org_id = :oid"),
            {"oid": org_id},
        )
    ).fetchone()
    return Details(*row) if row else None


async def save_details(session: AsyncSession, org_id: uuid.UUID, new: Details) -> None:
    """Commits."""
    await session.execute(text("SELECT 1 FROM organizations WHERE id = :oid FOR UPDATE"), {"oid": org_id})
    old = await get_details(session, org_id)
    if old is not None:
        # The amount of a running subscription is fixed, so its tax must stay the same
        paying = await session.execute(
            text("SELECT 1 FROM subscriptions WHERE org_id = :oid AND status <> 'ended' AND tax IS NOT NULL LIMIT 1"),
            {"oid": org_id},
        )
        rules = await load_rules(session)
        if paying.first() and _treatment(rules, old) != _treatment(rules, new):
            raise HTTPException(
                status_code=409,
                detail="This would change the tax on your subscription. Cancel the subscription or open payment "
                       "first, then subscribe again with the new details",
            )
    await session.execute(
        text(
            "INSERT INTO billing_details (org_id, name, address, country, region, tax_number) "
            "VALUES (:oid, :name, :address, :country, :region, :tax_number) ON CONFLICT (org_id) DO UPDATE SET "
            "name = EXCLUDED.name, address = EXCLUDED.address, country = EXCLUDED.country, "
            "region = EXCLUDED.region, tax_number = EXCLUDED.tax_number, updated_at = NOW()"
        ),
        {"oid": org_id, **vars(new)},
    )
    await session.commit()


def _treatment(rules: List[Rule], details: Details) -> tuple:
    rule = tax.find_rule(rules, details.country, details.region)
    return rule.taxes, rule.reverse_charge and bool(details.tax_number)


def _quote(rules: List[Rule], details: Details, plan: Plan) -> Dict[str, Any]:
    return tax.quote(
        Decimal(str(plan.price_monthly)), plan.currency, tax.find_rule(rules, details.country, details.region),
        included=setting("tax_prices") == "included", has_tax_number=bool(details.tax_number),
    )


async def quote(session: AsyncSession, org_id: Any, plan: Plan) -> Optional[Dict[str, Any]]:
    """How the plan's price is made up for this customer; None while tax is turned off."""
    if not setting("tax_enabled"):
        return None
    details = await get_details(session, org_id)
    if details is None:
        raise HTTPException(status_code=409, detail="Please enter your billing details first")
    return _quote(await load_rules(session), details, plan)


async def billing_view(session: AsyncSession, org_id: Any) -> Optional[Dict[str, Any]]:
    """Billing details, and what each plan costs with them. None while tax is turned off."""
    if not setting("tax_enabled"):
        return None
    details = await get_details(session, org_id)
    rules = await load_rules(session)
    return {
        "details": vars(details) if details else None,
        "quotes": {p.code: _quote(rules, details, p) for p in plans() if p.price_monthly > 0} if details else {},
    }


# -- Invoices -----------------------------------------------------------------


async def issue(session: AsyncSession, sub: Any, payment_id: Any, payment: Any) -> None:
    """Create the invoice of a payment, in the caller's transaction."""
    if sub.tax is None:
        return
    details = await get_details(session, sub.org_id)
    amount = Decimal(payment.amount)
    if amount == Decimal(sub.tax["total"]) and payment.currency == sub.currency:
        parts = {key: sub.tax[key] for key in ("net", "taxes", "total")}
    else:  # for example a partial payment
        parts = tax.split(amount, [{"name": t["name"], "percent": t["percent"]} for t in sub.tax["taxes"]], payment.currency)

    zone = ZoneInfo(setting("business_timezone"))
    today = datetime.now(zone).date()
    series = tax.invoice_series(setting("invoice_prefix"), today, setting("invoice_year_start"))
    # The row stays locked until the commit, and a rollback gives the number back: no gaps
    number = (
        await session.execute(
            text(
                "INSERT INTO invoice_series (series, last_number) VALUES (:series, 1) "
                "ON CONFLICT (series) DO UPDATE SET last_number = invoice_series.last_number + 1 "
                "RETURNING last_number"
            ),
            {"series": series},
        )
    ).scalar_one()
    data = {
        "seller": {
            "name": setting("business_name"), "address": setting("business_address"),
            "country": COUNTRIES.get(setting("business_country"), ""), "tax_number": setting("tax_number"),
            "email": setting("support_email"),
        },
        "buyer": {
            "name": details.name, "address": details.address, "country": COUNTRIES[details.country],
            "country_code": details.country, "region": region_name(details.country, details.region),
            "region_code": details.region, "tax_number": details.tax_number,
        } if details else None,
        "description": f"{setting('site_name')} {get_plan(sub.plan).name}, one month",
        "service_code": setting("tax_service_code"),
        "currency": payment.currency,
        "paid_on": payment.paid_at.astimezone(zone).date().isoformat(),
        **parts,
        "reverse_charge": sub.tax["reverse_charge"], "note": sub.tax["note"], "footer": setting("invoice_footer"),
    }
    await session.execute(
        text(
            "INSERT INTO invoices (payment_id, org_id, number, issued_on, data) "
            "VALUES (:pid, :oid, :number, :day, :data)"
        ),
        {"pid": payment_id, "oid": sub.org_id, "number": f"{series}{number:04d}", "day": today,
         "data": json.dumps(data)},
    )


async def get_invoice(session: AsyncSession, invoice_id: uuid.UUID) -> Any:
    row = (
        await session.execute(
            text("SELECT id, org_id, number, issued_on, data FROM invoices WHERE id = :id"), {"id": invoice_id}
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Invoice not found")
    return row


def show(row: Any) -> Dict[str, Any]:
    return {"id": str(row.id), "number": row.number, "issued_on": row.issued_on.isoformat(), **row.data}


async def list_invoices(session: AsyncSession, first: date, last: date) -> List[Any]:
    """Invoices issued from ``first`` to ``last``, both included."""
    rows = await session.execute(
        text(
            "SELECT id, org_id, number, issued_on, data FROM invoices WHERE issued_on BETWEEN :first AND :last "
            "ORDER BY issued_on, created_at, number"
        ),
        {"first": first, "last": last},
    )
    return list(rows.fetchall())


def _cell(value: Any) -> Any:
    # Spreadsheets run cells that start like a formula, and customers choose their own names
    return f"'{value}" if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def to_csv(rows: List[Any]) -> str:
    """One line per invoice, with a column for each tax that occurs."""
    names = list(dict.fromkeys(t["name"] for r in rows for t in r.data["taxes"]))
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([
        "Invoice", "Date", "Paid on", "Customer", "Customer tax number", "Country", "Region", "Region code",
        "Service code", "Currency", "Before tax", *(f"{n} %" for n in names), *names, "Total", "Reverse charge",
    ])
    for r in rows:
        d, buyer = r.data, r.data["buyer"] or {}
        taxes = {t["name"]: t for t in d["taxes"]}
        writer.writerow([_cell(v) for v in [
            r.number, r.issued_on.isoformat(), d["paid_on"], buyer.get("name"), buyer.get("tax_number"),
            buyer.get("country"), buyer.get("region"), buyer.get("region_code"), d["service_code"], d["currency"],
            d["net"], *(taxes.get(n, {}).get("percent", "") for n in names),
            *(taxes.get(n, {}).get("amount", "") for n in names), d["total"], "yes" if d["reverse_charge"] else "",
        ]])
    return out.getvalue()
