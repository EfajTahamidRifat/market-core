"""Pricing rules. The server computes every price; client-sent prices are ignored."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import and_, case, func, or_

from app.common.time import utcnow
from app.modules.catalog.models import ProductVariant


def sale_active(variant: ProductVariant, at: datetime | None = None) -> bool:
    at = at or utcnow()
    if variant.sale_price is None:
        return False
    if variant.sale_starts_at and variant.sale_starts_at > at:
        return False
    return not (variant.sale_ends_at and variant.sale_ends_at <= at)


def unit_price(variant: ProductVariant, at: datetime | None = None) -> int:
    """Price the customer pays for one unit right now, in minor units."""
    if sale_active(variant, at):
        assert variant.sale_price is not None  # noqa: S101 - narrowed by sale_active
        return variant.sale_price
    return variant.price


def effective_price_sql():
    """SQL expression equal to unit_price(), for filtering and sorting in the database."""
    now = func.now()
    on_sale = and_(
        ProductVariant.sale_price.is_not(None),
        or_(ProductVariant.sale_starts_at.is_(None), ProductVariant.sale_starts_at <= now),
        or_(ProductVariant.sale_ends_at.is_(None), ProductVariant.sale_ends_at > now),
    )
    return case((on_sale, ProductVariant.sale_price), else_=ProductVariant.price)
