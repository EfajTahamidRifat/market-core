"""The Stripe adapter, tested offline: signatures are built the way Stripe builds them
and API calls go to a stub client."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app.modules.payments.providers.base import PaymentProviderError, WebhookVerificationError
from app.modules.payments.providers.signing import sign
from app.modules.payments.providers.stripe_provider import StripeProvider

SECRET = "whsec_unit_test"


def _event(kind: str, obj: dict) -> bytes:
    return json.dumps(
        {"id": "evt_1", "object": "event", "type": kind, "data": {"object": obj}}
    ).encode()


def test_requires_secret_key():
    with pytest.raises(ValueError):
        StripeProvider("", SECRET)


def test_parses_signed_payment_succeeded_event():
    provider = StripeProvider("sk_test_dummy", SECRET)
    payload = _event(
        "payment_intent.succeeded",
        {
            "id": "pi_123",
            "object": "payment_intent",
            "status": "succeeded",
            "amount": 5000,
            "amount_received": 5000,
            "currency": "usd",
            "metadata": {"order_number": "MC-1"},
        },
    )
    event = provider.parse_webhook(payload, sign(payload, SECRET))
    assert (event.type, event.payment_id, event.amount, event.status) == (
        "payment.succeeded",
        "pi_123",
        5000,
        "succeeded",
    )


def test_failed_payment_event_carries_error():
    provider = StripeProvider("sk_test_dummy", SECRET)
    payload = _event(
        "payment_intent.payment_failed",
        {
            "id": "pi_9",
            "object": "payment_intent",
            "status": "requires_payment_method",
            "amount": 100,
            "currency": "usd",
            "last_payment_error": {"message": "Card declined"},
        },
    )
    event = provider.parse_webhook(payload, sign(payload, SECRET))
    assert event.type == "payment.failed" and event.error == "Card declined"


def test_refund_event():
    provider = StripeProvider("sk_test_dummy", SECRET)
    payload = _event(
        "refund.updated",
        {
            "id": "re_1",
            "object": "refund",
            "status": "succeeded",
            "amount": 300,
            "payment_intent": "pi_1",
        },
    )
    event = provider.parse_webhook(payload, sign(payload, SECRET))
    assert (event.type, event.refund_id, event.status) == ("refund.updated", "re_1", "succeeded")


def test_bad_signature_and_unknown_events():
    provider = StripeProvider("sk_test_dummy", SECRET)
    payload = _event("payment_intent.succeeded", {"id": "pi_1"})
    with pytest.raises(WebhookVerificationError):
        provider.parse_webhook(payload, sign(payload, "whsec_other"))
    with pytest.raises(WebhookVerificationError):
        provider.parse_webhook(payload, None)
    other = _event("customer.created", {"id": "cus_1", "object": "customer"})
    assert provider.parse_webhook(other, sign(other, SECRET)).type == "ignored"


def test_missing_webhook_secret_is_refused():
    provider = StripeProvider("sk_test_dummy", "")
    payload = _event("payment_intent.succeeded", {"id": "pi_1"})
    with pytest.raises(WebhookVerificationError):
        provider.parse_webhook(payload, sign(payload, "x"))


class _StubIntents:
    def __init__(self):
        self.calls = []

    def create(self, params, options=None):
        self.calls.append((params, options))
        return {
            "id": "pi_new",
            "status": "requires_payment_method",
            "amount": params["amount"],
            "currency": params["currency"],
            "client_secret": "pi_new_secret",
        }


def test_create_payment_sends_idempotency_key_and_metadata():
    provider = StripeProvider("sk_test_dummy", SECRET)
    intents = _StubIntents()
    provider.client = SimpleNamespace(v1=SimpleNamespace(payment_intents=intents))
    pp = provider.create_payment(
        amount=1500,
        currency="usd",
        idempotency_key="order-MC-1-payment",
        metadata={"order_number": "MC-1"},
        receipt_email="a@b.co",
    )
    params, options = intents.calls[0]
    assert options == {"idempotency_key": "order-MC-1-payment"}
    assert params["automatic_payment_methods"] == {"enabled": True}
    assert (pp.id, pp.status, pp.client_secret) == ("pi_new", "requires_payment", "pi_new_secret")


def test_network_errors_are_marked_retryable():
    import stripe

    provider = StripeProvider("sk_test_dummy", SECRET)

    class Failing:
        def create(self, params, options=None):
            raise stripe.APIConnectionError("timeout")

    provider.client = SimpleNamespace(v1=SimpleNamespace(payment_intents=Failing()))
    with pytest.raises(PaymentProviderError) as err:
        provider.create_payment(
            amount=1, currency="usd", idempotency_key="k", metadata={}, receipt_email=None
        )
    assert err.value.retryable is True
