"""Refunds.

A refund is saved as `pending` and committed before the provider is called, then the
provider is called outside any lock with the idempotency key `refund-<id>`. If the
process dies in between, reconciliation retries with the same key, so the customer is
never refunded twice.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import select

from app.common.errors import BusinessRuleViolation, NotFound
from app.common.money import format_amount
from app.common.time import utcnow
from app.extensions import db
from app.modules.audit import service as audit
from app.modules.inventory import service as inventory
from app.modules.notifications.service import queue_email
from app.modules.orders import service as orders
from app.modules.orders.models import Order
from app.modules.orders.state import REFUNDABLE
from app.modules.payments.models import Payment
from app.modules.payments.providers import get_provider
from app.modules.payments.providers.base import PaymentProviderError, ProviderRefund, WebhookEvent
from app.modules.refunds.models import Refund

logger = logging.getLogger(__name__)
OPEN = ("requested", "pending")


def _succeeded_payment(order_id: int) -> Payment:
    payment = db.session.execute(
        select(Payment)
        .where(Payment.order_id == order_id, Payment.status == "succeeded")
        .order_by(Payment.id)
        .limit(1)
    ).scalar_one_or_none()
    if payment is None:
        raise BusinessRuleViolation("This order has no completed payment", code="no_payment")
    return payment


def _open_refund_exists(order_id: int) -> bool:
    return (
        db.session.execute(
            select(Refund.id).where(Refund.order_id == order_id, Refund.status.in_(OPEN)).limit(1)
        ).first()
        is not None
    )


def _check_amount(order: Order, amount: int) -> None:
    if amount <= 0 or amount > order.refundable_amount:
        raise BusinessRuleViolation(
            "Refund amount must be between 1 and the amount still refundable",
            code="invalid_refund_amount",
            details={"refundable": order.refundable_amount},
        )


def get_refund(refund_id: int) -> Refund:
    refund = db.session.get(Refund, refund_id)
    if refund is None:
        raise NotFound("Refund not found")
    return refund


def request_refund(user_id: int, number: str, reason: str, amount: int | None) -> Refund:
    order = orders.lock_order(orders.get_customer_order(user_id, number).id)
    if order.status not in REFUNDABLE:
        raise BusinessRuleViolation("This order cannot be refunded", code="not_refundable")
    if _open_refund_exists(order.id):
        raise BusinessRuleViolation("A refund request is already open", code="refund_open")
    amount = order.refundable_amount if amount is None else amount
    _check_amount(order, amount)
    refund = Refund(
        order_id=order.id,
        payment_id=_succeeded_payment(order.id).id,
        amount=amount,
        reason=reason,
        requested_by=user_id,
    )
    db.session.add(refund)
    order.status_before_refund = order.status
    orders.transition(order, "refund_pending", actor_id=user_id, note="refund requested")
    db.session.flush()
    audit.record("refund.requested", "refund", refund.id, {"amount": amount}, actor_id=user_id)
    db.session.commit()
    return refund


def approve(refund_id: int, actor_id: int, restock: bool, note: str = "") -> Refund:
    refund = get_refund(refund_id)
    order = orders.lock_order(refund.order_id)
    refund = db.session.execute(
        select(Refund).where(Refund.id == refund_id).with_for_update()
    ).scalar_one()
    if refund.status not in {"requested", "failed"}:
        raise BusinessRuleViolation("This refund is not waiting for a decision", code="not_open")
    _check_amount(order, refund.amount)
    if restock and refund.amount != order.refundable_amount:
        raise BusinessRuleViolation("Restocking is only allowed for a full refund")
    refund.status = "pending"
    refund.restock = restock
    refund.decided_by = actor_id
    refund.decision_note = note
    audit.record("refund.approved", "refund", refund.id, {"restock": restock})
    db.session.commit()
    return execute(refund.id)


def reject(refund_id: int, actor_id: int, note: str) -> Refund:
    refund = get_refund(refund_id)
    order = orders.lock_order(refund.order_id)
    refund = db.session.execute(
        select(Refund).where(Refund.id == refund_id).with_for_update()
    ).scalar_one()
    if refund.status != "requested":
        raise BusinessRuleViolation("This refund is not waiting for a decision", code="not_open")
    refund.status = "rejected"
    refund.decided_by = actor_id
    refund.decision_note = note
    _leave_refund_pending(order, actor_id, "refund rejected")
    queue_email(
        order.email,
        "refund_rejected",
        {
            "order_number": order.number,
            "name": order.shipping_address.get("full_name", ""),
            "note": note,
        },
        user_id=order.user_id,
    )
    audit.record("refund.rejected", "refund", refund.id, {"note": note})
    db.session.commit()
    return refund


def issue(order_id: int, amount: int, reason: str, restock: bool, actor_id: int) -> Refund:
    """Staff-initiated refund without a customer request."""
    order = orders.lock_order(order_id)
    if order.status not in REFUNDABLE | {"refund_pending"}:
        raise BusinessRuleViolation("This order cannot be refunded", code="not_refundable")
    if _open_refund_exists(order.id):
        raise BusinessRuleViolation("A refund is already in progress", code="refund_open")
    _check_amount(order, amount)
    if restock and amount != order.refundable_amount:
        raise BusinessRuleViolation("Restocking is only allowed for a full refund")
    refund = Refund(
        order_id=order.id,
        payment_id=_succeeded_payment(order.id).id,
        amount=amount,
        reason=reason,
        status="pending",
        restock=restock,
        requested_by=actor_id,
        decided_by=actor_id,
    )
    db.session.add(refund)
    db.session.flush()
    audit.record("refund.issued", "refund", refund.id, {"amount": amount, "restock": restock})
    db.session.commit()
    return execute(refund.id)


def create_system_refund(
    order: Order, payment: Payment, amount: int, reason: str, *, affects_order: bool = True
) -> Refund:
    """Refund created by the system (late or duplicate payment). Caller commits, then
    the payment service executes it."""
    refund = Refund(
        order_id=order.id,
        payment_id=payment.id,
        amount=amount,
        reason=reason,
        status="pending",
        affects_order=affects_order,
    )
    db.session.add(refund)
    db.session.flush()
    audit.record("refund.system", "refund", refund.id, {"amount": amount, "reason": reason})
    return refund


def execute(refund_id: int) -> Refund:
    """Send a pending refund to the provider and record the result."""
    refund = get_refund(refund_id)
    if refund.status != "pending":
        return refund
    payment = db.session.get_one(Payment, refund.payment_id)
    try:
        pr = get_provider().create_refund(
            payment_id=payment.provider_payment_id,
            amount=refund.amount,
            idempotency_key=f"refund-{refund.order_id}-{refund.id}",
            metadata={"refund_id": str(refund.id), "order_id": str(refund.order_id)},
        )
    except PaymentProviderError as exc:
        order = orders.lock_order(refund.order_id)
        refund = db.session.get_one(Refund, refund_id)
        refund.failure_reason = str(exc)[:1000]
        if not exc.retryable:
            refund.status = "failed"
            _leave_refund_pending(order, None, "refund failed at provider")
        audit.record("refund.provider_error", "refund", refund.id, {"retryable": exc.retryable})
        db.session.commit()
        return refund
    return _apply(refund_id, pr)


def _apply(refund_id: int, pr: ProviderRefund) -> Refund:
    order_id = db.session.get_one(Refund, refund_id).order_id
    order = orders.lock_order(order_id)
    refund = db.session.execute(
        select(Refund).where(Refund.id == refund_id).with_for_update()
    ).scalar_one()
    refund.provider_refund_id = refund.provider_refund_id or pr.id
    if refund.status != "pending":
        db.session.commit()
        return refund
    if pr.status == "succeeded":
        _complete(order, refund)
    elif pr.status in {"failed", "canceled"}:
        refund.status = "failed"
        refund.failure_reason = "Provider reported the refund as failed"
        _leave_refund_pending(order, None, "refund failed")
    db.session.commit()
    return refund


def _complete(order: Order, refund: Refund) -> None:
    refund.status = "succeeded"
    refund.completed_at = utcnow()
    if not refund.affects_order:
        audit.record("refund.succeeded", "refund", refund.id, {"amount": refund.amount})
        return
    order.refunded_total += refund.amount
    if refund.restock:
        inventory.restock_returned(
            order.id,
            [(i.variant_id, i.quantity) for i in order.items if i.variant_id],
            refund.decided_by,
        )
    if order.status == "cancelled":
        pass  # system refund of a late payment; order stays cancelled
    elif order.refunded_total >= order.grand_total:
        orders.transition(order, "refunded", note="fully refunded")
    else:
        _leave_refund_pending(order, None, "partial refund completed")
    queue_email(
        order.email,
        "refund_issued",
        {
            "order_number": order.number,
            "name": order.shipping_address.get("full_name", ""),
            "amount": format_amount(refund.amount, order.currency),
        },
        user_id=order.user_id,
    )
    audit.record("refund.succeeded", "refund", refund.id, {"amount": refund.amount})


def _leave_refund_pending(order: Order, actor_id: int | None, note: str) -> None:
    if order.status == "refund_pending":
        back_to = order.status_before_refund or "paid"
        orders.transition(order, back_to, actor_id=actor_id, note=note)
        order.status_before_refund = None


def apply_provider_refund_event(event: WebhookEvent) -> str:
    refund = db.session.execute(
        select(Refund).where(Refund.provider_refund_id == event.refund_id)
    ).scalar_one_or_none()
    if refund is None:
        return "unknown_refund"
    _apply(
        refund.id,
        ProviderRefund(
            id=event.refund_id or "",
            status=event.status or "pending",
            amount=event.amount or refund.amount,
        ),
    )
    return f"refund_{db.session.get_one(Refund, refund.id).status}"


def reconcile_pending_refunds(older_than: timedelta = timedelta(minutes=10)) -> int:
    cutoff = utcnow() - older_than
    ids = list(
        db.session.execute(
            select(Refund.id)
            .where(Refund.status == "pending", Refund.updated_at < cutoff)
            .limit(100)
        ).scalars()
    )
    provider = get_provider()
    for refund_id in ids:
        refund = db.session.get_one(Refund, refund_id)
        try:
            if refund.provider_refund_id:
                _apply(refund_id, provider.retrieve_refund(refund.provider_refund_id))
            else:
                execute(refund_id)
        except PaymentProviderError:
            db.session.rollback()
            logger.warning("refund_reconcile_failed", extra={"refund_id": refund_id})
    return len(ids)
