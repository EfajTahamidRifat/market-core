"""Shipping and tax calculation, plus shipment records."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select

from app.common.errors import BusinessRuleViolation, Conflict, NotFound
from app.common.money import apply_basis_points
from app.extensions import db
from app.modules.audit import service as audit
from app.modules.shipping.models import ShippingMethod, TaxRate


def methods_for_country(country: str) -> list[ShippingMethod]:
    country = country.upper()
    rows = db.session.execute(
        select(ShippingMethod)
        .where(ShippingMethod.is_active.is_(True))
        .order_by(ShippingMethod.base_rate)
    ).scalars()
    return [m for m in rows if not m.countries or country in m.countries]


def get_method_for(code: str, country: str) -> ShippingMethod:
    for method in methods_for_country(country):
        if method.code == code:
            return method
    raise BusinessRuleViolation(
        "This shipping method is not available for the address", code="shipping_unavailable"
    )


def shipping_cost(method: ShippingMethod, merchandise_total: int, item_count: int) -> int:
    """merchandise_total is the subtotal after discounts."""
    if method.free_over is not None and merchandise_total >= method.free_over:
        return 0
    return method.base_rate + method.per_item_rate * max(item_count - 1, 0)


@dataclass
class TaxResult:
    rate_bp: int
    amount: int


def find_tax_rate(country: str, region: str) -> TaxRate | None:
    country, region = country.upper(), region.strip().lower()
    rates = db.session.execute(select(TaxRate).where(TaxRate.country == country)).scalars().all()
    regional = [r for r in rates if r.region and r.region.lower() == region]
    if regional:
        return regional[0]
    national = [r for r in rates if r.region == ""]
    return national[0] if national else None


def calculate_tax(country: str, region: str, taxable_goods: int, shipping: int) -> TaxResult:
    rate = find_tax_rate(country, region)
    if rate is None:
        return TaxResult(0, 0)
    base = taxable_goods + (shipping if rate.applies_to_shipping else 0)
    return TaxResult(rate.rate_bp, apply_basis_points(base, rate.rate_bp))


# --- admin management --------------------------------------------------------


def create_method(data: dict) -> ShippingMethod:
    if db.session.execute(
        select(ShippingMethod.id).where(ShippingMethod.code == data["code"])
    ).first():
        raise Conflict("A shipping method with this code exists", code="code_taken")
    method = ShippingMethod(**data)
    db.session.add(method)
    db.session.flush()
    audit.record("shipping_method.created", "shipping_method", method.id, {"code": method.code})
    db.session.commit()
    return method


def update_method(method_id: int, changes: dict) -> ShippingMethod:
    method = db.session.get(ShippingMethod, method_id)
    if method is None:
        raise NotFound("Shipping method not found")
    for key, value in changes.items():
        if value is not None or key == "free_over":
            setattr(method, key, value)
    if method.max_days < method.min_days:
        raise BusinessRuleViolation("max_days must be at least min_days")
    audit.record("shipping_method.updated", "shipping_method", method.id, changes)
    db.session.commit()
    return method


def upsert_tax_rate(data: dict) -> TaxRate:
    country, region = data["country"].upper(), data.get("region", "").strip()
    rate = db.session.execute(
        select(TaxRate).where(
            TaxRate.country == country, func.lower(TaxRate.region) == region.lower()
        )
    ).scalar_one_or_none()
    if rate is None:
        rate = TaxRate(country=country, region=region)
        db.session.add(rate)
    rate.name = data["name"]
    rate.rate_bp = data["rate_bp"]
    rate.applies_to_shipping = data.get("applies_to_shipping", False)
    db.session.flush()
    audit.record("tax_rate.saved", "tax_rate", rate.id, data)
    db.session.commit()
    return rate


def delete_tax_rate(rate_id: int) -> None:
    rate = db.session.get(TaxRate, rate_id)
    if rate is None:
        raise NotFound("Tax rate not found")
    audit.record("tax_rate.deleted", "tax_rate", rate.id, {"country": rate.country})
    db.session.delete(rate)
    db.session.commit()
