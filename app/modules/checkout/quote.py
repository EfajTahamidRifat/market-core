"""Server-side price calculation. Used for cart previews and for placing orders, so the
total a customer sees is computed by the same code that charges them."""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select

from app.common.errors import BusinessRuleViolation
from app.extensions import db
from app.modules.catalog.models import Product, ProductVariant
from app.modules.inventory.service import available_map
from app.modules.pricing.service import unit_price
from app.modules.promotions import service as promotions
from app.modules.shipping import service as shipping


@dataclass
class QuoteLine:
    variant: ProductVariant
    product: Product
    quantity: int
    unit_price: int
    available: int

    @property
    def line_total(self) -> int:
        return self.unit_price * self.quantity

    @property
    def sellable(self) -> bool:
        return (
            self.variant.is_active
            and self.product.status == "active"
            and self.available >= self.quantity
        )


@dataclass
class Quote:
    lines: list[QuoteLine]
    subtotal: int
    discount: int = 0
    shipping: int = 0
    tax: int = 0
    tax_rate_bp: int = 0
    coupon_code: str | None = None
    shipping_method_code: str | None = None
    shipping_method_name: str | None = None
    problems: list[dict] = field(default_factory=list)

    @property
    def total(self) -> int:
        return self.subtotal - self.discount + self.shipping + self.tax

    @property
    def item_count(self) -> int:
        return sum(line.quantity for line in self.lines)


def build_lines(items: list[tuple[int, int]]) -> tuple[list[QuoteLine], list[dict]]:
    """items: (variant_id, quantity). Prices come only from the database."""
    if not items:
        return [], []
    ids = [vid for vid, _ in items]
    rows = db.session.execute(
        select(ProductVariant, Product)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(ProductVariant.id.in_(ids))
    ).all()
    found = {v.id: (v, p) for v, p in rows}
    stock = available_map(ids)
    lines, problems = [], []
    for variant_id, quantity in items:
        if variant_id not in found:
            problems.append({"variant_id": variant_id, "problem": "unavailable"})
            continue
        variant, product = found[variant_id]
        line = QuoteLine(variant, product, quantity, unit_price(variant), stock[variant_id])
        if not (variant.is_active and product.status == "active"):
            problems.append({"variant_id": variant_id, "problem": "unavailable"})
        elif line.available < quantity:
            problems.append(
                {
                    "variant_id": variant_id,
                    "problem": "insufficient_stock",
                    "available": line.available,
                }
            )
        lines.append(line)
    return lines, problems


def build_quote(
    items: list[tuple[int, int]],
    *,
    user_id: int | None,
    country: str | None = None,
    region: str = "",
    shipping_method_code: str | None = None,
    coupon_code: str | None = None,
) -> Quote:
    lines, problems = build_lines(items)
    subtotal = sum(line.line_total for line in lines)
    quote = Quote(lines=lines, subtotal=subtotal, problems=problems)

    discount = promotions.quote_discount(coupon_code, subtotal, user_id)
    quote.discount = discount.amount
    quote.coupon_code = discount.coupon.code if discount.coupon else None

    if country and shipping_method_code:
        method = shipping.get_method_for(shipping_method_code, country)
        quote.shipping_method_code = method.code
        quote.shipping_method_name = method.name
        quote.shipping = (
            0
            if discount.free_shipping
            else shipping.shipping_cost(method, subtotal - quote.discount, quote.item_count)
        )
    if country:
        tax = shipping.calculate_tax(country, region, subtotal - quote.discount, quote.shipping)
        quote.tax, quote.tax_rate_bp = tax.amount, tax.rate_bp
    return quote


def require_sellable(quote: Quote) -> None:
    if not quote.lines:
        raise BusinessRuleViolation("Your cart is empty", code="cart_empty")
    if quote.problems:
        raise BusinessRuleViolation(
            "Some items in your cart are unavailable",
            code="cart_has_problems",
            details=quote.problems,
        )
