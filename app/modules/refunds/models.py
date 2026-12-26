"""Refund requests and provider refunds."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import IdMixin, TimestampMixin
from app.extensions import db

REFUND_STATUSES = ("requested", "rejected", "pending", "succeeded", "failed")


class Refund(IdMixin, TimestampMixin, db.Model):
    __tablename__ = "refunds"
    __table_args__ = (
        CheckConstraint(f"status IN {REFUND_STATUSES}", name="status_valid"),
        CheckConstraint("amount > 0", name="amount_positive"),
    )

    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id", ondelete="RESTRICT"))
    amount: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="requested", nullable=False, index=True)
    restock: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # False for refunds of an extra (duplicate) payment, which never counted toward the
    # order total.
    affects_order: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    provider_refund_id: Mapped[str | None] = mapped_column(String(100), unique=True)
    requested_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decision_note: Mapped[str] = mapped_column(Text, default="", nullable=False)
    failure_reason: Mapped[str | None] = mapped_column(Text)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
