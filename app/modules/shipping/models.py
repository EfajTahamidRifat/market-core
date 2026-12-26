"""Shipping methods, shipments and tax rates."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import IdMixin, TimestampMixin
from app.extensions import db


class ShippingMethod(IdMixin, TimestampMixin, db.Model):
    __tablename__ = "shipping_methods"
    __table_args__ = (
        CheckConstraint("base_rate >= 0 AND per_item_rate >= 0", name="rates_non_negative"),
        CheckConstraint("free_over IS NULL OR free_over >= 0", name="free_over_non_negative"),
        CheckConstraint("min_days >= 0 AND max_days >= min_days", name="days_valid"),
    )

    code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    base_rate: Mapped[int] = mapped_column(BigInteger, nullable=False)
    per_item_rate: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    free_over: Mapped[int | None] = mapped_column(BigInteger)
    # Empty list means the method ships to every country.
    countries: Mapped[list[str]] = mapped_column(ARRAY(String(2)), default=list, nullable=False)
    min_days: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    max_days: Mapped[int] = mapped_column(Integer, default=7, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Shipment(IdMixin, TimestampMixin, db.Model):
    __tablename__ = "shipments"
    __table_args__ = (
        CheckConstraint("status IN ('shipped', 'delivered')", name="status_valid"),
    )

    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), index=True, nullable=False
    )
    carrier: Mapped[str] = mapped_column(String(60), nullable=False)
    tracking_number: Mapped[str] = mapped_column(String(100), nullable=False)
    tracking_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="shipped", nullable=False)
    shipped_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TaxRate(IdMixin, TimestampMixin, db.Model):
    """Tax rate for a country, or for one region of it. Region '' covers the whole
    country; a region-specific rate wins over the country rate."""

    __tablename__ = "tax_rates"
    __table_args__ = (
        UniqueConstraint("country", "region", name="uq_tax_rates_country_region"),
        CheckConstraint("rate_bp >= 0 AND rate_bp <= 10000", name="rate_range"),
    )

    country: Mapped[str] = mapped_column(String(2), nullable=False)
    region: Mapped[str] = mapped_column(String(100), default="", nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    rate_bp: Mapped[int] = mapped_column(Integer, nullable=False)
    applies_to_shipping: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
