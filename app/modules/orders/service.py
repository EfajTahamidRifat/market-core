"""Order lifecycle operations. All status changes go through `transition`."""

from __future__ import annotations

import secrets

from flask import current_app
from sqlalchemy import select

from app.common.errors import BusinessRuleViolation, NotFound
from app.common.money import format_amount
from app.common.time import utcnow
from app.extensions import db
from app.modules.audit import service as audit
from app.modules.inventory import service as inventory
from app.modules.notifications.service import queue_email
from app.modules.orders.models import Order, OrderStatusChange
from app.modules.orders.state import check_transition
from app.modules.promotions import service as promotions
from app.modules.shipping.models import Shipment

_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def new_order_number() -> str:
    return "MC-" + "".join(secrets.choice(_ALPHABET) for _ in range(10))


def lock_order(order_id: int) -> Order:
    order = db.session.execute(
        select(Order).where(Order.id == order_id).with_for_update()
    ).scalar_one_or_none()
    if order is None:
        raise NotFound("Order not found")
    return order


def get_customer_order(user_id: int, number: str) -> Order:
    order = db.session.execute(
        select(Order).where(Order.number == number, Order.user_id == user_id)
    ).scalar_one_or_none()
    if order is None:
        raise NotFound("Order not found")
    return order


def get_order(order_id: int) -> Order:
    order = db.session.get(Order, order_id)
    if order is None:
        raise NotFound("Order not found")
    return order


def transition(
    order: Order, target: str, *, actor_id: int | None = None, note: str = "", system: bool = False
) -> None:
    """Move an order to a new status. The caller holds the row lock and commits."""
    check_transition(order.status, target, system=system)
    previous = order.status
    order.status = target
    now = utcnow()
    if target == "paid":
        order.paid_at = order.paid_at or now
    if target == "cancelled":
        order.cancelled_at = now
    db.session.add(
        OrderStatusChange(
            order_id=order.id, from_status=previous, to_status=target, actor_id=actor_id, note=note
        )
    )


def _notify(order: Order, template: str, **extra) -> None:
    context = {
        "order_number": order.number,
        "name": order.shipping_address.get("full_name", ""),
        "total": format_amount(order.grand_total, order.currency),
        **extra,
    }
    queue_email(order.email, template, context, user_id=order.user_id)


def cancel_unpaid(order: Order, reason: str, *, actor_id: int | None = None) -> None:
    """Cancel an order that has not been paid: free its stock and coupon use."""
    transition(order, "cancelled", actor_id=actor_id, note=reason)
    order.cancel_reason = reason
    inventory.release(order.id)
    promotions.release_use(order.id)
    _notify(order, "order_cancelled", reason=reason)


def mark_processing(order_id: int, actor_id: int) -> Order:
    order = lock_order(order_id)
    transition(order, "processing", actor_id=actor_id)
    audit.record("order.processing", "order", order.id)
    db.session.commit()
    return order


def ship(
    order_id: int, carrier: str, tracking_number: str, tracking_url: str, actor_id: int
) -> Order:
    order = lock_order(order_id)
    if order.status == "paid":
        transition(order, "processing", actor_id=actor_id, note="auto before shipping")
    transition(order, "shipped", actor_id=actor_id)
    db.session.add(
        Shipment(
            order_id=order.id,
            carrier=carrier,
            tracking_number=tracking_number,
            tracking_url=tracking_url,
            shipped_at=utcnow(),
        )
    )
    audit.record(
        "order.shipped", "order", order.id, {"carrier": carrier, "tracking": tracking_number}
    )
    _notify(order, "order_shipped", carrier=carrier, tracking_number=tracking_number)
    db.session.commit()
    return order


def deliver(order_id: int, actor_id: int) -> Order:
    order = lock_order(order_id)
    transition(order, "delivered", actor_id=actor_id)
    now = utcnow()
    for shipment in shipments_for(order.id):
        if shipment.status != "delivered":
            shipment.status = "delivered"
            shipment.delivered_at = now
    audit.record("order.delivered", "order", order.id)
    _notify(order, "order_delivered")
    db.session.commit()
    return order


def customer_cancel(user_id: int, number: str) -> Order:
    order = get_customer_order(user_id, number)
    order = lock_order(order.id)
    if order.status not in {"pending", "payment_pending"}:
        raise BusinessRuleViolation(
            "This order can no longer be cancelled. Request a refund instead.",
            code="not_cancellable",
        )
    from app.modules.payments.service import cancel_open_payments

    cancel_open_payments(order)
    if order.status == "paid":  # payment completed while we were cancelling
        db.session.commit()
        raise BusinessRuleViolation(
            "Payment for this order just completed. Request a refund instead.",
            code="not_cancellable",
        )
    cancel_unpaid(order, "Cancelled by customer", actor_id=user_id)
    audit.record("order.cancelled", "order", order.id, {"by": "customer"}, actor_id=user_id)
    db.session.commit()
    return order


def shipments_for(order_id: int) -> list[Shipment]:
    return list(
        db.session.execute(
            select(Shipment).where(Shipment.order_id == order_id).order_by(Shipment.id)
        ).scalars()
    )


def currency() -> str:
    return current_app.config["STORE_CURRENCY"]
