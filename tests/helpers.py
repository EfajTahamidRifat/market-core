"""Shared test flows: put items in a cart, check out, and send signed webhooks."""

from __future__ import annotations

import json
import uuid

from app.modules.payments.providers import get_provider
from app.modules.payments.providers.signing import sign

WEBHOOK_SECRET = "whsec_test_secret"


def add_to_cart(client, headers, variant_id: int, quantity: int = 1):
    res = client.post(
        "/api/v1/cart/items", json={"variant_id": variant_id, "quantity": quantity}, headers=headers
    )
    assert res.status_code == 200, res.json
    return res


def checkout(
    client, headers, address_id: int, method: str = "standard", key: str | None = None, **extra
):
    body = {"address_id": address_id, "shipping_method": method, **extra}
    return client.post(
        "/api/v1/checkout",
        json=body,
        headers={**headers, "Idempotency-Key": key or uuid.uuid4().hex},
    )


def send_webhook(client, event: dict, secret: str = WEBHOOK_SECRET, timestamp: int | None = None):
    payload = json.dumps(event).encode()
    return client.post(
        "/api/v1/payments/webhook",
        data=payload,
        content_type="application/json",
        headers={"Stripe-Signature": sign(payload, secret, timestamp)},
    )


def payment_event(
    provider_payment_id: str,
    kind: str = "payment.succeeded",
    amount: int | None = None,
    event_id: str | None = None,
    currency: str = "usd",
    **kw,
) -> dict:
    return {
        "id": event_id or f"evt_{uuid.uuid4().hex}",
        "type": kind,
        "payment_id": provider_payment_id,
        "amount": amount,
        "currency": currency,
        **kw,
    }


def pay(client, app, order_number_or_payment_id: str, amount: int | None = None):
    """Mark the fake provider payment succeeded and deliver the webhook."""
    provider = get_provider()
    pid = order_number_or_payment_id
    provider.mark(pid, "succeeded")
    return send_webhook(client, payment_event(pid, amount=amount))
