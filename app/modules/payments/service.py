"""Payment lifecycle.

Rules:
- The browser never confirms a payment. Only a verified webhook or a direct query to
  the provider (reconciliation) can mark a payment as succeeded.
- Each webhook event id is stored once; repeats are acknowledged and ignored.
- The paid amount and currency must match the order, or the payment is held for review.
- Lock order: the order row first, then the payment row.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.common.errors import NotFound
from app.common.money import format_amount
from app.common.time import utcnow
from app.extensions import db
from app.modules.audit import service as audit
from app.modules.cart.service import clear_user_cart
from app.modules.inventory import service as inventory
from app.modules.orders import service as orders
from app.modules.orders.models import Order
from app.modules.payments.models import Payment, PaymentEvent
from app.modules.payments.providers import get_provider
from app.modules.payments.providers.base import (
    PaymentProviderError,
    ProviderPayment,
    WebhookEvent,
)
from app.modules.promotions import service as promotions

logger = logging.getLogger(__name__)

OPEN_STATUSES = ("requires_payment", "processing", "failed")
RECONCILE_AFTER = timedelta(minutes=10)


def create_for_order(order: Order) -> tuple[Payment, ProviderPayment]:
    """Create the provider payment. Called outside any database lock."""
    provider = get_provider()
    key = f"order-{order.number}-payment"
    pp = provider.create_payment(
        amount=order.grand_total,
        currency=order.currency,
        idempotency_key=key,
        metadata={"order_id": str(order.id), "order_number": order.number},
        receipt_email=order.email,
    )
    payment = Payment(
        order_id=order.id,
        provider=provider.name,
        provider_payment_id=pp.id,
        amount=order.grand_total,
        currency=order.currency,
        status=pp.status,
        idempotency_key=key,
    )
    return payment, pp


def payments_for(order_id: int) -> list[Payment]:
    return list(
        db.session.execute(
            select(Payment).where(Payment.order_id == order_id).order_by(Payment.id)
        ).scalars()
    )


def latest_payment(order_id: int) -> Payment | None:
    items = payments_for(order_id)
    return items[-1] if items else None


def client_secret_for(order: Order) -> str | None:
    """Return the client secret so the customer can (re)try paying, only while the
    order is still waiting for payment."""
    payment = latest_payment(order.id)
    if order.status != "payment_pending" or payment is None or payment.status not in OPEN_STATUSES:
        return None
    try:
        return get_provider().retrieve_payment(payment.provider_payment_id).client_secret
    except PaymentProviderError:
        logger.warning("client_secret_lookup_failed", extra={"order_id": order.id})
        return None


def _lock_payment(payment_id: int) -> Payment:
    return db.session.execute(
        select(Payment).where(Payment.id == payment_id).with_for_update()
    ).scalar_one()


def apply_payment_status(
    order: Order, payment: Payment, pp: ProviderPayment, *, source: str
) -> tuple[str, list[int]]:
    """Apply a provider status to our records. Caller holds the order lock and commits.

    Returns (outcome, refund_ids_to_execute_after_commit).
    """
    if pp.status == "succeeded":
        return _on_succeeded(order, payment, pp, source=source)
    if payment.status in {"succeeded", "review"}:
        return "ignored_final_payment", []
    if pp.status == "processing":
        payment.status = "processing"
        return "processing", []
    if pp.status == "failed":
        payment.status = "failed"
        payment.last_error = (pp.last_error or "Payment failed")[:1000]
        return "failed", []
    if pp.status == "canceled":
        payment.status = "canceled"
        if order.status in {"pending", "payment_pending"}:
            orders.cancel_unpaid(order, "Payment was cancelled")
        return "canceled", []
    return "no_change", []


def _on_succeeded(order: Order, payment: Payment, pp: ProviderPayment, *, source: str):
    from app.modules.refunds import service as refunds

    if payment.status == "succeeded":
        return "duplicate", []
    if pp.amount != payment.amount or pp.currency.lower() != payment.currency.lower():
        payment.status = "review"
        payment.last_error = f"Amount mismatch: provider {pp.amount} {pp.currency}"
        audit.record(
            "payment.amount_mismatch",
            "payment",
            payment.id,
            {"expected": payment.amount, "received": pp.amount},
        )
        logger.error("payment_amount_mismatch", extra={"payment_id": payment.id})
        return "amount_mismatch", []

    payment.status = "succeeded"
    payment.succeeded_at = utcnow()

    if order.status == "payment_pending":
        inventory.commit(order.id)
        promotions.confirm_use(order.id)
        orders.transition(order, "paid", note=f"payment confirmed via {source}")
        _after_paid(order)
        return "paid", []

    if order.status == "cancelled":
        # The payment arrived after the order expired. Take the stock again if possible.
        lines = [(i.variant_id, i.quantity) for i in order.items if i.variant_id is not None]
        complete = len(lines) == len(order.items)
        savepoint = db.session.begin_nested()
        try:
            if not complete:
                raise inventory.OutOfStock("A purchased item no longer exists")
            inventory.reserve(order.id, lines, utcnow() + timedelta(minutes=5))
            inventory.commit(order.id)
            savepoint.commit()
        except inventory.OutOfStock:
            savepoint.rollback()
            refund = refunds.create_system_refund(
                order, payment, order.grand_total, "Paid after expiry and stock is gone"
            )
            return "late_payment_refunded", [refund.id]
        promotions.confirm_use(order.id)
        order.cancel_reason = None
        order.cancelled_at = None
        orders.transition(order, "paid", note="late payment accepted", system=True)
        _after_paid(order)
        return "late_payment_accepted", []

    # Order already paid by another payment (for example a double submit). Refund this one.
    refund = refunds.create_system_refund(
        order,
        payment,
        payment.amount,
        "Duplicate payment for an already paid order",
        affects_order=False,
    )
    return "duplicate_payment_refunded", [refund.id]


def _after_paid(order: Order) -> None:
    clear_user_cart(order.user_id)
    audit.record("order.paid", "order", order.id, {"total": order.grand_total})
    orders._notify(order, "order_confirmed", total=format_amount(order.grand_total, order.currency))


def cancel_open_payments(order: Order) -> None:
    """Cancel provider payments for an unpaid order. If one actually succeeded, apply it
    instead (the order becomes paid). Caller holds the order lock."""
    provider = get_provider()
    for payment in payments_for(order.id):
        if payment.status not in OPEN_STATUSES:
            continue
        payment = _lock_payment(payment.id)
        pp = provider.retrieve_payment(payment.provider_payment_id)
        if pp.status == "succeeded":
            _, refund_ids = apply_payment_status(order, payment, pp, source="cancel_check")
            _run_refunds_after_commit(refund_ids)
            return
        if pp.status != "canceled":
            try:
                pp = provider.cancel_payment(payment.provider_payment_id)
            except PaymentProviderError:
                pp = provider.retrieve_payment(payment.provider_payment_id)
                if pp.status == "succeeded":
                    _, refund_ids = apply_payment_status(order, payment, pp, source="cancel_check")
                    _run_refunds_after_commit(refund_ids)
                    return
                raise
        payment.status = "canceled"


_REFUNDS_KEY = "refunds_to_execute"


def _run_refunds_after_commit(refund_ids: list[int]) -> None:
    if refund_ids:
        db.session.info.setdefault(_REFUNDS_KEY, []).extend(refund_ids)


def execute_queued_refunds() -> None:
    from app.modules.refunds import service as refunds

    for refund_id in db.session.info.pop(_REFUNDS_KEY, []):
        try:
            refunds.execute(refund_id)
        except Exception:
            # Stays pending; reconciliation retries with the same idempotency key.
            logger.exception("queued_refund_failed", extra={"refund_id": refund_id})
            db.session.rollback()


# --- webhooks ----------------------------------------------------------------


def process_webhook(payload: bytes, signature_header: str | None) -> str:
    provider = get_provider()
    event = provider.parse_webhook(payload, signature_header)  # raises on bad signature
    if event.type == "ignored":
        return "ignored"
    row = PaymentEvent(
        provider=provider.name,
        provider_event_id=event.id,
        event_type=event.type,
        data={
            "payment_id": event.payment_id,
            "refund_id": event.refund_id,
            "amount": event.amount,
            "currency": event.currency,
            "status": event.status,
        },
    )
    db.session.add(row)
    try:
        db.session.flush()
    except IntegrityError:
        db.session.rollback()
        return "duplicate_event"
    outcome, refund_ids = _dispatch(event, row)
    row.outcome = outcome
    db.session.commit()
    db.session.info.setdefault(_REFUNDS_KEY, []).extend(refund_ids)
    execute_queued_refunds()
    return outcome


def _dispatch(event: WebhookEvent, row: PaymentEvent) -> tuple[str, list[int]]:
    if event.type.startswith("payment."):
        return _dispatch_payment(event, row)
    if event.type == "refund.updated":
        from app.modules.refunds import service as refunds

        return refunds.apply_provider_refund_event(event), []
    return "ignored", []


def _dispatch_payment(event: WebhookEvent, row: PaymentEvent) -> tuple[str, list[int]]:
    found = db.session.execute(
        select(Payment).where(Payment.provider_payment_id == event.payment_id)
    ).scalar_one_or_none()
    if found is None:
        logger.warning("webhook_unknown_payment", extra={"payment_id": event.payment_id})
        return "unknown_payment", []
    row.payment_id = found.id
    order = orders.lock_order(found.order_id)
    payment = _lock_payment(found.id)
    status = {
        "payment.succeeded": "succeeded",
        "payment.failed": "failed",
        "payment.canceled": "canceled",
        "payment.processing": "processing",
    }[event.type]
    pp = ProviderPayment(
        id=payment.provider_payment_id,
        status=status,
        amount=event.amount if event.amount is not None else payment.amount,
        currency=event.currency or payment.currency,
        last_error=event.error,
    )
    return apply_payment_status(order, payment, pp, source="webhook")


# --- reconciliation ------------------------------------------------------------


def reconcile_pending_payments(older_than: timedelta = RECONCILE_AFTER) -> int:
    """Ask the provider about payments that have been open for a while. Catches
    webhooks that never arrived. Returns the number of payments checked."""
    from app.modules.refunds import service as refunds

    cutoff = utcnow() - older_than
    candidates = db.session.execute(
        select(Payment.id, Payment.order_id)
        .join(Order, Order.id == Payment.order_id)
        .where(
            Payment.status.in_(("requires_payment", "processing")),
            Payment.created_at < cutoff,
            Order.status == "payment_pending",
        )
        .limit(200)
    ).all()
    provider = get_provider()
    checked = 0
    for payment_id, order_id in candidates:
        try:
            payment = db.session.get_one(Payment, payment_id)
            pp = provider.retrieve_payment(payment.provider_payment_id)
            order = orders.lock_order(order_id)
            payment = _lock_payment(payment_id)
            outcome, refund_ids = apply_payment_status(order, payment, pp, source="reconciliation")
            db.session.add(
                PaymentEvent(
                    payment_id=payment.id,
                    provider=provider.name,
                    provider_event_id=f"reconcile-{payment.id}-{utcnow().timestamp()}",
                    event_type="reconciliation",
                    data={"status": pp.status},
                    outcome=outcome,
                )
            )
            db.session.commit()
            _run_refunds_after_commit(refund_ids)
            execute_queued_refunds()
            checked += 1
        except PaymentProviderError:
            db.session.rollback()
            logger.warning("reconcile_provider_error", extra={"payment_id": payment_id})
    checked += refunds.reconcile_pending_refunds()
    return checked


def get_payment(payment_id: int) -> Payment:
    payment = db.session.get(Payment, payment_id)
    if payment is None:
        raise NotFound("Payment not found")
    return payment


def events_for_order(order_id: int) -> list[PaymentEvent]:
    return list(
        db.session.execute(
            select(PaymentEvent)
            .join(Payment, Payment.id == PaymentEvent.payment_id)
            .where(Payment.order_id == order_id)
            .order_by(PaymentEvent.id)
        ).scalars()
    )
