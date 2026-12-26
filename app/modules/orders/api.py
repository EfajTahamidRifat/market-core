"""Checkout and order endpoints for customers and staff."""

from __future__ import annotations

from typing import Any

from flask import Blueprint, request
from sqlalchemy import func, or_, select

from app.common.api import USER, endpoint
from app.common.errors import BusinessRuleViolation
from app.common.pagination import Page, PageQuery, paginate
from app.extensions import db, limiter
from app.modules.checkout import service as checkout_service
from app.modules.identity.auth import current_user
from app.modules.orders import service
from app.modules.orders.models import Order
from app.modules.orders.schemas import (
    AdminCancelIn,
    AdminOrderQuery,
    CheckoutIn,
    CheckoutOut,
    OrderAdminOut,
    OrderItemOut,
    OrderOut,
    OrderSummaryOut,
    PaymentStatusOut,
    RefundOut,
    RefundRequestIn,
    ShipIn,
    ShipmentOut,
    StatusChangeOut,
)
from app.modules.payments import service as payments
from app.modules.refunds import service as refunds
from app.modules.refunds.models import Refund

bp = Blueprint("orders", __name__, url_prefix="/api/v1")
TAGS = ["Orders"]
ADMIN_TAGS = ["Admin: Orders"]


def order_out(order: Order, admin: bool = False) -> OrderOut:
    data: dict[str, Any] = dict(
        number=order.number,
        status=order.status,
        currency=order.currency,
        subtotal=order.subtotal,
        discount_total=order.discount_total,
        shipping_total=order.shipping_total,
        tax_total=order.tax_total,
        grand_total=order.grand_total,
        refunded_total=order.refunded_total,
        coupon_code=order.coupon_code,
        shipping_method=order.shipping_method_name,
        shipping_address=order.shipping_address,
        customer_note=order.customer_note,
        items=[OrderItemOut.model_validate(i, from_attributes=True) for i in order.items],
        shipments=[
            ShipmentOut.model_validate(s, from_attributes=True)
            for s in service.shipments_for(order.id)
        ],
        history=[StatusChangeOut.model_validate(h, from_attributes=True) for h in order.history],
        created_at=order.created_at,
        paid_at=order.paid_at,
        cancelled_at=order.cancelled_at,
        cancel_reason=order.cancel_reason,
    )
    if admin:
        return OrderAdminOut(id=order.id, user_id=order.user_id, email=order.email, **data)
    return OrderOut(**data)


# --- customer ----------------------------------------------------------------


@bp.post("/checkout")
@limiter.limit("20 per minute")
@endpoint(
    "Place an order from the cart and start payment. Requires an Idempotency-Key header.",
    tags=TAGS,
    body=CheckoutIn,
    response=CheckoutOut,
    status=201,
    auth=USER,
)
def checkout(body: CheckoutIn):
    result = checkout_service.checkout(
        current_user(), body.model_dump(), request.headers.get("Idempotency-Key")
    )
    return CheckoutOut(
        order=order_out(result.order),
        payment_client_secret=result.client_secret,
        replayed=result.replayed,
    )


@bp.get("/orders")
@endpoint("List my orders", tags=TAGS, query=PageQuery, response=Page[OrderSummaryOut], auth=USER)
def my_orders(query: PageQuery):
    stmt = select(Order).where(Order.user_id == current_user().id).order_by(Order.id.desc())
    rows, total = paginate(stmt, query.page, query.per_page)
    return Page[OrderSummaryOut](
        items=[
            OrderSummaryOut(
                number=o.number,
                status=o.status,
                currency=o.currency,
                grand_total=o.grand_total,
                item_count=sum(i.quantity for i in o.items),
                created_at=o.created_at,
            )
            for o in rows
        ],
        page=query.page,
        per_page=query.per_page,
        total=total,
    )


@bp.get("/orders/<number>")
@endpoint("Get one of my orders, with tracking", tags=TAGS, response=OrderOut, auth=USER)
def my_order(number: str):
    return order_out(service.get_customer_order(current_user().id, number))


@bp.get("/orders/<number>/payment")
@endpoint(
    "Payment status, and the client secret while payment is still open",
    tags=TAGS,
    response=PaymentStatusOut,
    auth=USER,
)
def my_order_payment(number: str):
    order = service.get_customer_order(current_user().id, number)
    payment = payments.latest_payment(order.id)
    return PaymentStatusOut(
        order_status=order.status,
        payment_status=payment.status if payment else None,
        amount=order.grand_total,
        currency=order.currency,
        client_secret=payments.client_secret_for(order),
    )


@bp.post("/orders/<number>/cancel")
@endpoint("Cancel an unpaid order", tags=TAGS, response=OrderOut, auth=USER)
def cancel_my_order(number: str):
    try:
        order = service.customer_cancel(current_user().id, number)
    finally:
        payments.execute_queued_refunds()
    return order_out(order)


@bp.post("/orders/<number>/refund-request")
@endpoint(
    "Ask for a refund", tags=TAGS, body=RefundRequestIn, response=RefundOut, status=201, auth=USER
)
def request_refund(number: str, body: RefundRequestIn):
    refund = refunds.request_refund(current_user().id, number, body.reason, body.amount)
    return RefundOut.model_validate(refund, from_attributes=True)


@bp.get("/orders/<number>/refunds")
@endpoint("Refunds for one of my orders", tags=TAGS, response=list[RefundOut], auth=USER)
def my_refunds(number: str):
    order = service.get_customer_order(current_user().id, number)
    rows = db.session.execute(
        select(Refund).where(Refund.order_id == order.id).order_by(Refund.id)
    ).scalars()
    return [RefundOut.model_validate(r, from_attributes=True).model_dump(mode="json") for r in rows]


# --- admin -------------------------------------------------------------------


@bp.get("/admin/orders")
@endpoint(
    "Search orders",
    tags=ADMIN_TAGS,
    query=AdminOrderQuery,
    response=Page[OrderAdminOut],
    auth="orders:read",
)
def admin_orders(query: AdminOrderQuery):
    stmt = select(Order).order_by(Order.id.desc())
    if query.status:
        stmt = stmt.where(Order.status == query.status)
    if query.q:
        term = query.q.strip()
        stmt = stmt.where(
            or_(Order.number == term.upper(), func.lower(Order.email) == term.lower())
        )
    if query.created_from:
        stmt = stmt.where(Order.created_at >= query.created_from)
    if query.created_to:
        stmt = stmt.where(Order.created_at < query.created_to)
    rows, total = paginate(stmt, query.page, query.per_page)
    return Page[OrderAdminOut](
        items=[order_out(o, admin=True) for o in rows],  # type: ignore[misc]
        page=query.page,
        per_page=query.per_page,
        total=total,
    )


@bp.get("/admin/orders/<int:order_id>")
@endpoint("Get an order", tags=ADMIN_TAGS, response=OrderAdminOut, auth="orders:read")
def admin_order(order_id: int):
    return order_out(service.get_order(order_id), admin=True)


@bp.post("/admin/orders/<int:order_id>/processing")
@endpoint(
    "Start processing a paid order", tags=ADMIN_TAGS, response=OrderAdminOut, auth="orders:write"
)
def admin_processing(order_id: int):
    return order_out(service.mark_processing(order_id, current_user().id), admin=True)


@bp.post("/admin/orders/<int:order_id>/ship")
@endpoint(
    "Mark an order shipped with tracking details",
    tags=ADMIN_TAGS,
    body=ShipIn,
    response=OrderAdminOut,
    auth="orders:write",
)
def admin_ship(order_id: int, body: ShipIn):
    order = service.ship(
        order_id, body.carrier, body.tracking_number, body.tracking_url, current_user().id
    )
    return order_out(order, admin=True)


@bp.post("/admin/orders/<int:order_id>/deliver")
@endpoint("Mark an order delivered", tags=ADMIN_TAGS, response=OrderAdminOut, auth="orders:write")
def admin_deliver(order_id: int):
    return order_out(service.deliver(order_id, current_user().id), admin=True)


@bp.post("/admin/orders/<int:order_id>/cancel")
@endpoint(
    "Cancel an order. Paid orders are refunded in full.",
    tags=ADMIN_TAGS,
    body=AdminCancelIn,
    response=OrderAdminOut,
    auth="orders:write",
)
def admin_cancel(order_id: int, body: AdminCancelIn):
    from app.modules.audit import service as audit

    actor = current_user()
    order = service.lock_order(order_id)
    if order.status in {"pending", "payment_pending"}:
        try:
            payments.cancel_open_payments(order)
            if order.status in {"pending", "payment_pending"}:
                service.cancel_unpaid(order, body.reason, actor_id=actor.id)
            audit.record("order.cancelled", "order", order.id, {"reason": body.reason})
            db.session.commit()
        finally:
            payments.execute_queued_refunds()
        return order_out(service.get_order(order_id), admin=True)
    if order.status in {"paid", "processing"}:
        db.session.commit()
        refunds.issue(order_id, order.refundable_amount, body.reason, body.restock, actor.id)
        return order_out(service.get_order(order_id), admin=True)
    db.session.rollback()
    raise BusinessRuleViolation(
        "Shipped or closed orders cannot be cancelled. Issue a refund instead.",
        code="not_cancellable",
    )
