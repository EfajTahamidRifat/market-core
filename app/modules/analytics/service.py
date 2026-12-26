"""Sales reporting with SQL aggregates. Revenue counts orders that were paid, minus
refunds, in the store currency."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Date, cast, func, select

from app.extensions import db
from app.modules.inventory.models import InventoryItem
from app.modules.orders.models import Order, OrderItem
from app.modules.refunds.models import Refund

PAID_STATUSES = ("paid", "processing", "shipped", "delivered", "refund_pending", "refunded")


def summary(start: datetime, end: datetime) -> dict:
    paid = select(
        func.count(Order.id),
        func.coalesce(func.sum(Order.grand_total), 0),
        func.coalesce(func.sum(Order.discount_total), 0),
        func.coalesce(func.sum(Order.tax_total), 0),
        func.coalesce(func.sum(Order.shipping_total), 0),
    ).where(Order.paid_at >= start, Order.paid_at < end, Order.status.in_(PAID_STATUSES))
    count, gross, discounts, tax, shipping = db.session.execute(paid).one()
    refunded = db.session.execute(
        select(func.coalesce(func.sum(Refund.amount), 0)).where(
            Refund.status == "succeeded",
            Refund.completed_at >= start,
            Refund.completed_at < end,
            Refund.affects_order.is_(True),
        )
    ).scalar_one()
    count, gross = int(count), int(gross)
    return {
        "orders": count,
        "gross_revenue": gross,
        "refunds": int(refunded),
        "net_revenue": gross - int(refunded),
        "discounts": int(discounts),
        "tax_collected": int(tax),
        "shipping_collected": int(shipping),
        "average_order_value": (gross // count) if count else 0,
    }


def daily(start: datetime, end: datetime) -> list[dict]:
    day = cast(func.timezone("UTC", Order.paid_at), Date)
    rows = db.session.execute(
        select(day, func.count(Order.id), func.sum(Order.grand_total))
        .where(Order.paid_at >= start, Order.paid_at < end, Order.status.in_(PAID_STATUSES))
        .group_by(day)
        .order_by(day)
    ).all()
    return [
        {"date": d.isoformat(), "orders": int(n), "revenue": int(total)} for d, n, total in rows
    ]


def top_products(start: datetime, end: datetime, limit: int = 10) -> list[dict]:
    revenue = func.sum(OrderItem.line_total)
    rows = db.session.execute(
        select(OrderItem.product_id, OrderItem.product_name, func.sum(OrderItem.quantity), revenue)
        .join(Order, Order.id == OrderItem.order_id)
        .where(Order.paid_at >= start, Order.paid_at < end, Order.status.in_(PAID_STATUSES))
        .group_by(OrderItem.product_id, OrderItem.product_name)
        .order_by(revenue.desc())
        .limit(limit)
    ).all()
    return [
        {"product_id": pid, "name": name, "units": int(units), "revenue": int(rev)}
        for pid, name, units, rev in rows
    ]


def status_counts() -> dict[str, int]:
    rows = db.session.execute(select(Order.status, func.count()).group_by(Order.status)).all()
    return {s: int(n) for s, n in rows}


def low_stock_count() -> int:
    return int(
        db.session.execute(
            select(func.count())
            .select_from(InventoryItem)
            .where(
                InventoryItem.on_hand - InventoryItem.reserved <= InventoryItem.low_stock_threshold
            )
        ).scalar_one()
    )
