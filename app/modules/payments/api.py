"""Payment webhook and admin payment views."""

from __future__ import annotations

import logging
from datetime import datetime

from flask import Blueprint, jsonify, request
from pydantic import BaseModel
from sqlalchemy import select

from app.common.api import endpoint
from app.common.errors import error_body
from app.common.pagination import Page, PageQuery, paginate
from app.extensions import db, limiter
from app.modules.orders.service import get_order
from app.modules.payments import service
from app.modules.payments.models import Payment
from app.modules.payments.providers.base import WebhookVerificationError

bp = Blueprint("payments", __name__, url_prefix="/api/v1")
logger = logging.getLogger(__name__)
ADMIN_TAGS = ["Admin: Payments"]
MAX_WEBHOOK_BYTES = 512 * 1024


class PaymentOut(BaseModel):
    id: int
    order_id: int
    provider: str
    provider_payment_id: str
    amount: int
    currency: str
    status: str
    last_error: str | None
    created_at: datetime
    succeeded_at: datetime | None


class PaymentEventOut(BaseModel):
    id: int
    provider_event_id: str
    event_type: str
    outcome: str
    data: dict
    created_at: datetime


@bp.post("/payments/webhook")
@limiter.exempt
@endpoint(
    "Payment provider webhook (Stripe-Signature header required)",
    tags=["Payments"],
    extra_responses={400: "Invalid signature"},
)
def webhook():
    payload = request.get_data(cache=False)
    if len(payload) > MAX_WEBHOOK_BYTES:
        return jsonify(error_body("payload_too_large", "Payload too large")), 413
    try:
        outcome = service.process_webhook(payload, request.headers.get("Stripe-Signature"))
    except WebhookVerificationError:
        logger.warning("webhook_signature_rejected")
        return jsonify(error_body("invalid_signature", "Signature verification failed")), 400
    return {"received": True, "outcome": outcome}


@bp.get("/admin/payments")
@endpoint(
    "List payments",
    tags=ADMIN_TAGS,
    query=PageQuery,
    response=Page[PaymentOut],
    auth="payments:read",
)
def list_payments(query: PageQuery):
    rows, total = paginate(select(Payment).order_by(Payment.id.desc()), query.page, query.per_page)
    return Page[PaymentOut](
        items=[PaymentOut.model_validate(p, from_attributes=True) for p in rows],
        page=query.page,
        per_page=query.per_page,
        total=total,
    )


@bp.get("/admin/orders/<int:order_id>/payments")
@endpoint(
    "Payments and provider events for an order",
    tags=ADMIN_TAGS,
    response=dict,
    auth="payments:read",
)
def order_payments(order_id: int):
    get_order(order_id)
    return {
        "payments": [
            PaymentOut.model_validate(p, from_attributes=True).model_dump(mode="json")
            for p in service.payments_for(order_id)
        ],
        "events": [
            PaymentEventOut.model_validate(e, from_attributes=True).model_dump(mode="json")
            for e in service.events_for_order(order_id)
        ],
    }


@bp.post("/admin/payments/reconcile")
@endpoint(
    "Check open payments and refunds with the provider now",
    tags=ADMIN_TAGS,
    response=dict,
    auth="refunds:write",
)
def reconcile_now():
    from datetime import timedelta

    checked = service.reconcile_pending_payments(older_than=timedelta(0))
    db.session.commit()
    return {"checked": checked}
