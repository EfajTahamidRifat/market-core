"""Placing orders and expiring unpaid ones.

Checkout transaction boundaries:
1. Save an idempotency record (own transaction) so a repeated request is detected.
2. One transaction: create the order with price snapshots, lock and count the coupon,
   reserve stock with conditional updates. Any failure rolls all of it back.
3. Call the payment provider with no database lock held.
4. One transaction: store the payment and move the order to payment_pending.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass
from datetime import timedelta

from flask import current_app
from sqlalchemy import exists, or_, select
from sqlalchemy.exc import IntegrityError

from app.common.errors import (
    BusinessRuleViolation,
    Conflict,
    Forbidden,
    ServiceUnavailable,
    ValidationFailed,
)
from app.common.time import utcnow
from app.extensions import db
from app.modules.cart import service as carts
from app.modules.checkout.quote import Quote, build_quote, require_sellable
from app.modules.customers.service import get_address
from app.modules.identity.models import User
from app.modules.inventory import service as inventory
from app.modules.inventory.models import InventoryReservation
from app.modules.orders import service as orders
from app.modules.orders.models import Order, OrderItem, OrderStatusChange
from app.modules.payments import service as payments
from app.modules.payments.models import IdempotencyRecord
from app.modules.payments.providers.base import PaymentProviderError
from app.modules.promotions import service as promotions

logger = logging.getLogger(__name__)
IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9_\-]{8,100}$")


@dataclass
class CheckoutResult:
    order: Order
    client_secret: str | None
    replayed: bool = False


def _request_hash(data: dict) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


def _claim_idempotency_key(user_id: int, key: str, request_hash: str) -> IdempotencyRecord | Order:
    existing = db.session.execute(
        select(IdempotencyRecord).where(
            IdempotencyRecord.user_id == user_id,
            IdempotencyRecord.scope == "checkout",
            IdempotencyRecord.key == key,
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.request_hash != request_hash:
            raise ValidationFailed(
                "This Idempotency-Key was already used for a different request",
                code="idempotency_key_reused",
            )
        if existing.status == "completed" and existing.order_id is not None:
            return db.session.get_one(Order, existing.order_id)
        raise Conflict("This checkout is already being processed", code="checkout_in_progress")
    record = IdempotencyRecord(
        user_id=user_id, scope="checkout", key=key, request_hash=request_hash
    )
    db.session.add(record)
    try:
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        raise Conflict(
            "This checkout is already being processed", code="checkout_in_progress"
        ) from exc
    return record


def _forget_key(record_id: int) -> None:
    record = db.session.get(IdempotencyRecord, record_id)
    if record is not None:
        db.session.delete(record)
        db.session.commit()


def checkout(user: User, data: dict, idempotency_key: str | None) -> CheckoutResult:
    if not user.email_verified:
        raise Forbidden(
            "Confirm your email address before placing an order", code="email_unverified"
        )
    if not idempotency_key or not IDEMPOTENCY_KEY_RE.match(idempotency_key):
        raise ValidationFailed(
            "Send a unique Idempotency-Key header (8-100 letters, digits, - or _)",
            code="idempotency_key_required",
        )
    claimed = _claim_idempotency_key(user.id, idempotency_key, _request_hash(data))
    if isinstance(claimed, Order):
        return CheckoutResult(claimed, payments.client_secret_for(claimed), replayed=True)
    record_id = claimed.id

    try:
        order, _quote = _create_order(user, data)
    except Exception:
        db.session.rollback()
        _forget_key(record_id)
        raise

    try:
        payment, pp = payments.create_for_order(order)
    except PaymentProviderError as exc:
        logger.warning("checkout_payment_create_failed", extra={"order_id": order.id})
        locked = orders.lock_order(order.id)
        orders.cancel_unpaid(locked, "Payment could not be started")
        db.session.commit()
        _forget_key(record_id)
        raise ServiceUnavailable(
            "We could not reach the payment provider. Please try again.",
            code="payment_provider_unavailable",
        ) from exc

    locked = orders.lock_order(order.id)
    db.session.add(payment)
    orders.transition(locked, "payment_pending", note="payment created")
    record = db.session.get_one(IdempotencyRecord, record_id)
    record.status = "completed"
    record.order_id = locked.id
    db.session.commit()
    return CheckoutResult(locked, pp.client_secret)


def _create_order(user: User, data: dict) -> tuple[Order, Quote]:
    cart = carts.get_user_cart(user.id, create=False)
    items = [(i.variant_id, i.quantity) for i in cart.items] if cart else []
    address = get_address(user.id, data["address_id"])
    quote = build_quote(
        items,
        user_id=user.id,
        country=address.country,
        region=address.region,
        shipping_method_code=data["shipping_method"],
        coupon_code=data.get("coupon_code"),
    )
    require_sellable(quote)
    expected = data.get("expected_total")
    if expected is not None and expected != quote.total:
        raise Conflict(
            "Prices changed since you last viewed your cart. Review the new total.",
            code="price_changed",
            details={"total": quote.total},
        )

    cfg = current_app.config
    order = Order(
        number=orders.new_order_number(),
        user_id=user.id,
        email=user.email,
        status="pending",
        currency=cfg["STORE_CURRENCY"],
        subtotal=quote.subtotal,
        discount_total=quote.discount,
        shipping_total=quote.shipping,
        tax_total=quote.tax,
        grand_total=quote.total,
        shipping_method_code=quote.shipping_method_code or "",
        shipping_method_name=quote.shipping_method_name or "",
        shipping_address=address.as_snapshot(),
        tax_rate_bp=quote.tax_rate_bp,
        customer_note=data.get("note") or "",
    )
    for line in quote.lines:
        order.items.append(
            OrderItem(
                product_id=line.product.id,
                variant_id=line.variant.id,
                product_name=line.product.name,
                variant_name=line.variant.name,
                sku=line.variant.sku,
                options=dict(line.variant.options),
                unit_price=line.unit_price,
                quantity=line.quantity,
                line_total=line.line_total,
            )
        )
    db.session.add(order)
    db.session.flush()

    if quote.coupon_code:
        discount = promotions.reserve_use(quote.coupon_code, quote.subtotal, user.id, order.id)
        if discount.amount != quote.discount:
            raise Conflict("The coupon value changed. Review your cart.", code="price_changed")
        order.coupon_code = quote.coupon_code
        order.coupon_id = discount.coupon.id if discount.coupon else None

    expires = utcnow() + timedelta(minutes=cfg["RESERVATION_TTL_MINUTES"])
    inventory.reserve(order.id, [(line.variant.id, line.quantity) for line in quote.lines], expires)
    db.session.add(
        OrderStatusChange(
            order_id=order.id, from_status=None, to_status="pending", note="order created"
        )
    )
    db.session.commit()
    return order, quote


def expire_stale_orders(limit: int = 100) -> int:
    """Cancel unpaid orders whose reservations expired. Run every minute by Celery beat.

    Before cancelling, the provider is asked whether the payment actually succeeded, so
    a payment whose webhook is delayed is still honoured.
    """
    now = utcnow()
    ttl = timedelta(minutes=current_app.config["RESERVATION_TTL_MINUTES"])
    expired_reservation = exists().where(
        InventoryReservation.order_id == Order.id,
        InventoryReservation.status == "active",
        InventoryReservation.expires_at < now,
    )
    ids = list(
        db.session.execute(
            select(Order.id)
            .where(
                Order.status.in_(("pending", "payment_pending")),
                or_(expired_reservation, Order.created_at < now - ttl * 2),
            )
            .order_by(Order.id)
            .limit(limit)
        ).scalars()
    )
    cancelled = 0
    for order_id in ids:
        order = db.session.execute(
            select(Order).where(Order.id == order_id).with_for_update(skip_locked=True)
        ).scalar_one_or_none()
        if order is None or order.status not in ("pending", "payment_pending"):
            db.session.rollback()
            continue
        try:
            payments.cancel_open_payments(order)
        except PaymentProviderError:
            db.session.rollback()
            logger.warning("expire_provider_unreachable", extra={"order_id": order_id})
            continue
        if order.status in ("pending", "payment_pending"):
            orders.cancel_unpaid(order, "Payment was not completed in time")
            cancelled += 1
        db.session.commit()
        payments.execute_queued_refunds()
    return cancelled


def preview(user_id: int | None, items: list[tuple[int, int]], **kwargs) -> Quote:
    quote = build_quote(items, user_id=user_id, **kwargs)
    if not quote.lines:
        raise BusinessRuleViolation("Your cart is empty", code="cart_empty")
    return quote
