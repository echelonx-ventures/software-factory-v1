"""
Tax and invoices. The first half needs nothing; the second runs like test_payments.py.
"""

from __future__ import annotations

import csv
import io
from datetime import date, timedelta
from decimal import Decimal

import pytest

from platform_config import tax
from platform_config.places import check_gstin
from platform_config.tax import Rule
from test_payments import customer, fake, inbox, providers  # noqa: F401
from test_platform_config import admin, pytestmark as needs_api  # noqa: F401

GST = [{"name": "CGST", "percent": "9"}, {"name": "SGST", "percent": "9"}]
IGST = [{"name": "IGST", "percent": "18"}]
RULES = [
    {"country": "IN", "region": "27", "taxes": GST},
    {"country": "IN", "region": "", "taxes": IGST},
    {"country": "DE", "region": "", "taxes": [{"name": "VAT", "percent": "19"}], "reverse_charge": True, "note": "Reverse charge"},
    {"country": "", "region": "", "taxes": [], "note": "Export"},
]
GSTIN_MH = "27AAPFU0939F1ZV"


@pytest.mark.parametrize("currency", ["INR", "JPY"])
@pytest.mark.parametrize("included", [True, False])
def test_parts_always_add_up(currency, included):
    for rates in (GST, IGST, [{"name": "A", "percent": "9.975"}, {"name": "B", "percent": "5"}], []):
        for price in (1, 7, 49, 99.99, 100, 499, 1499.5, 99999.99):
            q = tax.quote(Decimal(str(price)), currency, Rule(taxes=rates), included=included, has_tax_number=False)
            assert Decimal(q["net"]) + sum(Decimal(t["amount"]) for t in q["taxes"]) == Decimal(q["total"])
            if rates is GST:
                assert q["taxes"][0]["amount"] == q["taxes"][1]["amount"]
            if currency == "JPY":
                assert "." not in q["total"] + q["net"]


def test_most_specific_rule_wins():
    rules = [Rule(r["country"], r["region"], r["taxes"], r.get("reverse_charge", False), r.get("note", "")) for r in RULES]
    assert tax.find_rule(rules, "IN", "27").taxes == GST
    assert tax.find_rule(rules, "IN", "29").taxes == IGST
    assert tax.find_rule(rules, "US", "Texas").note == "Export"
    assert tax.find_rule([], "US", "").taxes == []
    german = tax.find_rule(rules, "DE", "")
    assert tax.quote(Decimal(100), "EUR", german, included=False, has_tax_number=True)["total"] == "100.00"
    assert tax.quote(Decimal(100), "EUR", german, included=False, has_tax_number=False)["total"] == "119.00"


def test_gstin():
    check_gstin(GSTIN_MH)
    for wrong in ("27AAPFU0939F1ZW", "28AAPFU0939F1ZV", "99AAPFU0939F1ZV", "27AAPFU0939F1Z", ""):
        with pytest.raises(ValueError):
            check_gstin(wrong)


def test_financial_years():
    assert tax.invoice_series("INV", date(2027, 3, 31), 4) == "INV/26-27/"
    assert tax.invoice_series("INV", date(2027, 4, 1), 4) == "INV/27-28/"
    assert tax.invoice_series("INV", date(2027, 4, 1), 1) == "INV/2027/"
    assert len(tax.invoice_series("ABCD", date(2027, 4, 1), 4) + "99999") <= 16  # the limit for GST


@pytest.fixture(scope="module")
def taxed(admin):  # noqa: F811
    before = admin.ok("GET", "/api/v1/admin/settings")
    on = {"tax_enabled": True, "tax_prices": "added"}
    assert admin.call("PUT", "/api/v1/admin/settings", on)[0] == 400
    on |= {"business_name": "Acme Ltd", "business_address": "1 Main St, Pune", "business_country": "IN",
           "tax_number": GSTIN_MH, "tax_service_code": "998314", "invoice_year_start": 4,
           "business_timezone": "Asia/Kolkata"}
    assert "GSTIN" in admin.call("PUT", "/api/v1/admin/settings", {**on, "tax_number": "123"})[1]
    assert "time zone" in admin.call("PUT", "/api/v1/admin/settings", {**on, "business_timezone": "Mars"})[1]
    admin.ok("PUT", "/api/v1/admin/settings", on)
    assert admin.call("PUT", "/api/v1/admin/tax-rules", [RULES[1], RULES[1]])[0] == 400
    assert admin.call("PUT", "/api/v1/admin/tax-rules", [{**RULES[1], "taxes": [{"name": "X", "percent": "-1"}]}])[0] == 400
    admin.ok("PUT", "/api/v1/admin/tax-rules", RULES)
    yield
    admin.ok("PUT", "/api/v1/admin/settings", before)
    admin.ok("PUT", "/api/v1/admin/tax-rules", [])


def details(buyer, **changes):
    values = {"name": "Buyer", "address": "2 Side St", "country": "IN", "region": "27", "tax_number": "", **changes}
    return buyer.call("PUT", f"/api/v1/billing/details?org_id={buyer.org}", values)


@needs_api
def test_from_details_to_invoice(taxed, admin, providers, fake):  # noqa: F811
    buyer, other = customer(), customer()
    checkout = {"org_id": buyer.org, "plan": "pro", "provider_id": providers["stripe"]}
    status, message = buyer.call("POST", "/api/v1/billing/checkout", checkout)
    assert status == 409 and "billing details" in message

    assert details(buyer, region="")[0] == 400
    assert details(buyer, region="29", tax_number=GSTIN_MH)[0] == 400  # another state's number
    assert other.call("PUT", f"/api/v1/billing/details?org_id={buyer.org}",
                      {"name": "x", "address": "x", "country": "US"})[0] == 403
    status, view = details(buyer, tax_number=GSTIN_MH.lower(), name="=Evil()")
    quote = view["tax"]["quotes"]["pro"]
    assert quote["total"] == "57.82" and [t["amount"] for t in quote["taxes"]] == ["4.41", "4.41"]

    pending = buyer.buy("pro", providers["stripe"])["pending"]
    assert pending["amount"] == 57.82
    assert buyer.buy("pro", providers["stripe"])["pending"]["id"] == pending["id"]
    form = list(fake.sessions.values())[-1]["form"]
    assert form["line_items[0][price_data][unit_amount]"] == "5782"
    assert "including tax" in form["line_items[0][price_data][product_data][name]"]
    # The agreed amount contains one state's tax, so the place can't change now; the name can
    assert details(buyer, region="29")[0] == 409
    assert details(buyer, name="=Evil() Ltd", tax_number=GSTIN_MH)[0] == 200

    fake.pay_stripe(pending["checkout_url"].rsplit("/", 1)[1], 5782)
    paid = buyer.refresh(pending)["payments"]
    assert len(paid) == 1
    assert len(buyer.refresh(pending)["payments"]) == 1  # seeing the payment again adds no second invoice
    path = f"/api/v1/billing/invoices/{paid[0]['invoice']['id']}"
    invoice = buyer.ok("GET", path)
    assert (invoice["net"], invoice["total"], invoice["currency"]) == ("49.00", "57.82", "USD")
    assert invoice["buyer"]["region"] == "Maharashtra" and invoice["buyer"]["tax_number"] == GSTIN_MH
    assert invoice["seller"]["tax_number"] == GSTIN_MH and invoice["service_code"] == "998314"
    assert other.call("GET", path)[0] == 403
    assert other.call("GET", path.replace("billing", "admin"))[0] == 403

    # Two renewals, one of a different amount, get the next numbers without a gap
    subscription = list(fake.subs.values())[-1]
    first = subscription["invoices"][0]
    subscription["invoices"] += [{**first, "id": "in_2", "created": first["created"] + 1},
                                 {**first, "id": "in_3", "amount_paid": 1000}]
    numbers = [p["invoice"]["number"] for p in buyer.refresh(pending)["payments"]]
    last = sorted(int(n.rsplit("/", 1)[1]) for n in numbers)
    assert last == [last[0], last[0] + 1, last[0] + 2]
    # Changing the settings later does not change what was issued
    admin.ok("PUT", "/api/v1/admin/settings", {"business_name": "New Name"})
    assert buyer.ok("GET", path)["seller"]["name"] == "Acme Ltd"

    today = date.today()
    period = f"first={today - timedelta(days=2)}&last={today + timedelta(days=2)}"
    listed = admin.ok("GET", f"/api/v1/admin/invoices?{period}")
    assert set(numbers) <= {i["number"] for i in listed}
    response = admin.http.get(f"/api/v1/admin/invoices.csv?{period}")
    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
    row = next(r for r in rows if r["Invoice"] == invoice["number"])
    assert row["CGST"] == "4.41" and row["CGST %"] == "9" and row["Total"] == "57.82"
    assert row["Customer"] == "'=Evil() Ltd"  # not a formula
    assert buyer.http.get(f"/api/v1/admin/invoices.csv?{period}").status_code == 403


@needs_api
def test_places_are_treated_differently(taxed, admin, providers, inbox):  # noqa: F811
    buyer = customer()
    totals = {}
    for country, region in (("IN", "29"), ("US", ""), ("DE", "")):
        totals[country] = details(buyer, country=country, region=region)[1]["tax"]["quotes"]["pro"]
    assert [t["name"] for t in totals["IN"]["taxes"]] == ["IGST"] and totals["IN"]["total"] == "57.82"
    assert totals["US"]["total"] == "49.00" and totals["US"]["note"] == "Export"
    assert totals["DE"]["total"] == "58.31"
    business = details(buyer, country="DE", region="", tax_number="DE 123456789")[1]["tax"]["quotes"]["pro"]
    assert business["total"] == "49.00" and business["reverse_charge"]

    pending = buyer.buy("pro", providers["manual"])["pending"]
    admin.ok("POST", f"/api/v1/admin/manual-payments/{pending['id']}/record")
    invoice_id = buyer.billing()["payments"][0]["invoice"]["id"]
    invoice = admin.ok("GET", f"/api/v1/admin/invoices/{invoice_id}")
    assert invoice["reverse_charge"] and invoice["taxes"] == [] and invoice["note"] == "Reverse charge"
    mail = inbox.to(buyer.email, 1)[0]
    assert f"Invoice {invoice['number']}: https://example.com/invoices/{invoice_id}" in mail
