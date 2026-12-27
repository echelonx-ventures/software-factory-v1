"""Working out tax. No database access, so every rule can be tested on its own."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Dict, List, Optional

from platform_config.payments import decimals
from platform_config.places import COUNTRIES, REGIONS, check_gstin


@dataclass
class Rule:
    country: str = ""  # "" is any country
    region: str = ""  # "" is any region
    taxes: List[Dict[str, str]] = field(default_factory=list)  # name and percent
    reverse_charge: bool = False
    note: str = ""


@dataclass
class Details:
    """Who an invoice is addressed to."""

    name: str
    address: str
    country: str
    region: str
    tax_number: str


def _text(value: Any, label: str, longest: int, *, required: bool = True, lines: bool = False) -> str:
    value = "" if value is None else value
    if not isinstance(value, str) or len(value) > longest or (not lines and re.search(r"[\r\n]", value)):
        raise ValueError(f"{label} is not valid")
    value = value.replace("\r\n", "\n").strip()
    if required and not value:
        raise ValueError(f"{label} is required")
    return value


def _place(country: str, region: str, *, any_allowed: bool) -> None:
    if country not in COUNTRIES and not (any_allowed and country == ""):
        raise ValueError("Choose a country")
    if region and not country:
        raise ValueError("A region needs a country")
    if country in REGIONS and region not in REGIONS[country] and not (any_allowed and region == ""):
        raise ValueError("Choose a state")


def clean_rule(rule: Rule) -> Rule:
    region = _text(rule.region, "Region", 80, required=False)
    _place(rule.country, region, any_allowed=True)
    taxes = []
    for tax in rule.taxes:
        try:
            percent = Decimal(str(tax["percent"]))
        except (InvalidOperation, KeyError):
            raise ValueError("A tax rate must be a number") from None
        if not percent.is_finite() or not 0 < percent <= 100 or percent != round(percent, 4):
            raise ValueError("A tax rate must be above 0 and at most 100 percent")
        taxes.append({"name": _text(tax.get("name"), "The name of a tax", 40), "percent": f"{percent.normalize():f}"})
    if len({t["name"] for t in taxes}) != len(taxes):
        raise ValueError("Two taxes of the same place have the same name")
    if len(taxes) > 5:
        raise ValueError("A place can have at most 5 taxes")
    note = _text(rule.note, "The note", 500, required=False)
    return Rule(rule.country, region, taxes, rule.reverse_charge and bool(taxes), note)


def clean_details(name: Any, address: Any, country: Any, region: Any, tax_number: Any) -> Details:
    details = Details(
        _text(name, "Name", 200), _text(address, "Address", 500, lines=True), _text(country, "Country", 2),
        _text(region, "Region", 80, required=False),
        re.sub(r"[\s.-]", "", _text(tax_number, "Tax number", 40, required=False)).upper(),
    )
    _place(details.country, details.region, any_allowed=False)
    if details.country == "IN" and details.tax_number:
        check_gstin(details.tax_number)
        if details.tax_number[:2] != details.region:
            raise ValueError("This GSTIN belongs to another state")
    return details


def find_rule(rules: List[Rule], country: str, region: str) -> Rule:
    """The most specific rule for a place. Without one, no tax is charged."""
    for wanted in ((country, region.casefold()), (country, ""), ("", "")):
        for rule in rules:
            if (rule.country, rule.region.casefold()) == wanted:
                return rule
    return Rule()


def _round(amount: Decimal, currency: str) -> Decimal:
    return amount.quantize(Decimal(1).scaleb(-decimals(currency)), ROUND_HALF_UP)


def _lines(net: Decimal, taxes: List[Dict[str, str]], currency: str) -> List[Dict[str, str]]:
    return [{**t, "amount": str(_round(net * Decimal(t["percent"]) / 100, currency))} for t in taxes]


def split(total: Decimal, taxes: List[Dict[str, str]], currency: str) -> Dict[str, Any]:
    """Divide an amount that contains tax. The parts always add up to it exactly."""
    rate = sum((Decimal(t["percent"]) for t in taxes), Decimal(0))
    lines = _lines(total / (1 + rate / 100), taxes, currency)
    return {"net": str(total - sum(Decimal(line["amount"]) for line in lines)), "taxes": lines, "total": str(total)}


def quote(price: Decimal, currency: str, rule: Rule, *, included: bool, has_tax_number: bool) -> Dict[str, Any]:
    """What a customer pays for a plan, as kept with the subscription."""
    price = _round(price, currency)
    reverse = rule.reverse_charge and has_tax_number
    taxes = [] if reverse else rule.taxes
    if included:
        parts = split(price, taxes, currency)
    else:
        lines = _lines(price, taxes, currency)
        parts = {"net": str(price), "taxes": lines, "total": str(price + sum(Decimal(line["amount"]) for line in lines))}
    return {**parts, "reverse_charge": reverse, "note": rule.note}


def invoice_series(prefix: str, day: date, first_month: int) -> str:
    """Start of the invoice numbers of the financial year, for example INV/26-27/."""
    if first_month == 1:
        return f"{prefix}/{day.year}/"
    year = day.year if day.month >= first_month else day.year - 1
    return f"{prefix}/{year % 100:02d}-{(year + 1) % 100:02d}/"
