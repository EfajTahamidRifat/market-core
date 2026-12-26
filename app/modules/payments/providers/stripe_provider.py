"""Stripe adapter using PaymentIntents.

Card details are collected by Stripe.js / the Payment Element in the browser and go
directly to Stripe; this server only sees PaymentIntent ids and statuses.
"""

from __future__ import annotations

from typing import Any

import stripe

from app.modules.payments.providers.base import (
    PaymentProviderError,
    ProviderPayment,
    ProviderRefund,
    WebhookEvent,
    WebhookVerificationError,
)

_PAYMENT_STATUS = {
    "requires_payment_method": "requires_payment",
    "requires_confirmation": "requires_payment",
    "requires_action": "requires_payment",
    "requires_capture": "processing",
    "processing": "processing",
    "succeeded": "succeeded",
    "canceled": "canceled",
}

_EVENT_TYPES = {
    "payment_intent.succeeded": "payment.succeeded",
    "payment_intent.payment_failed": "payment.failed",
    "payment_intent.canceled": "payment.canceled",
    "payment_intent.processing": "payment.processing",
    "refund.created": "refund.updated",
    "refund.updated": "refund.updated",
    "refund.failed": "refund.updated",
}


def _plain(obj) -> dict:
    """Stripe SDK objects are not dicts; convert them before reading fields."""
    return obj.to_dict() if hasattr(obj, "to_dict") else dict(obj)


def _wrap(exc: Exception) -> PaymentProviderError:
    retryable = isinstance(exc, (stripe.APIConnectionError, stripe.RateLimitError)) or (
        isinstance(exc, stripe.APIError) and not isinstance(exc, stripe.InvalidRequestError)
    )
    message = getattr(exc, "user_message", None) or str(exc) or type(exc).__name__
    return PaymentProviderError(message, retryable=retryable)


class StripeProvider:
    name = "stripe"

    def __init__(self, secret_key: str, webhook_secret: str, timeout: int = 15):
        if not secret_key:
            raise ValueError("STRIPE_SECRET_KEY is required for the Stripe provider")
        self.webhook_secret = webhook_secret
        self.client = stripe.StripeClient(
            secret_key,
            max_network_retries=2,
            http_client=stripe.new_default_http_client(timeout=timeout),
        )

    @staticmethod
    def _payment(intent) -> ProviderPayment:
        intent = _plain(intent)
        error = None
        if intent.get("last_payment_error"):
            error = intent["last_payment_error"].get("message")
        status = _PAYMENT_STATUS.get(intent["status"], "requires_payment")
        if status == "requires_payment" and error:
            status = "failed"
        return ProviderPayment(
            id=intent["id"],
            status=status,
            amount=intent["amount"],
            currency=intent["currency"],
            client_secret=intent.get("client_secret"),
            last_error=error,
        )

    @staticmethod
    def _refund(refund) -> ProviderRefund:
        refund = _plain(refund)
        status = refund["status"]
        if status in {"requires_action", "pending"}:
            status = "pending"
        return ProviderRefund(
            id=refund["id"],
            status=status,
            amount=refund["amount"],
            payment_id=refund.get("payment_intent"),
        )

    def create_payment(self, *, amount, currency, idempotency_key, metadata, receipt_email):
        params: Any = {
            "amount": amount,
            "currency": currency,
            "automatic_payment_methods": {"enabled": True},
            "metadata": metadata,
        }
        if receipt_email:
            params["receipt_email"] = receipt_email
        try:
            intent = self.client.v1.payment_intents.create(
                params=params, options={"idempotency_key": idempotency_key}
            )
        except stripe.StripeError as exc:
            raise _wrap(exc) from exc
        return self._payment(intent)

    def retrieve_payment(self, payment_id):
        try:
            return self._payment(self.client.v1.payment_intents.retrieve(payment_id))
        except stripe.StripeError as exc:
            raise _wrap(exc) from exc

    def cancel_payment(self, payment_id):
        try:
            return self._payment(self.client.v1.payment_intents.cancel(payment_id))
        except stripe.StripeError as exc:
            raise _wrap(exc) from exc

    def create_refund(self, *, payment_id, amount, idempotency_key, metadata):
        try:
            refund = self.client.v1.refunds.create(
                params={"payment_intent": payment_id, "amount": amount, "metadata": metadata},
                options={"idempotency_key": idempotency_key},
            )
        except stripe.StripeError as exc:
            raise _wrap(exc) from exc
        return self._refund(refund)

    def retrieve_refund(self, refund_id):
        try:
            return self._refund(self.client.v1.refunds.retrieve(refund_id))
        except stripe.StripeError as exc:
            raise _wrap(exc) from exc

    def parse_webhook(self, payload: bytes, signature_header: str | None) -> WebhookEvent:
        if not self.webhook_secret:
            raise WebhookVerificationError("STRIPE_WEBHOOK_SECRET is not configured")
        try:
            event = stripe.Webhook.construct_event(payload, signature_header, self.webhook_secret)
        except (stripe.SignatureVerificationError, ValueError) as exc:
            raise WebhookVerificationError(str(exc)) from exc
        event = _plain(event)
        kind = _EVENT_TYPES.get(event["type"], "ignored")
        obj = event["data"]["object"]
        if kind.startswith("payment."):
            payment = self._payment(obj)
            return WebhookEvent(
                id=event["id"],
                type=kind,
                payment_id=payment.id,
                amount=obj.get("amount_received") or payment.amount,
                currency=payment.currency,
                status=payment.status,
                error=payment.last_error,
                metadata=dict(obj.get("metadata") or {}),
            )
        if kind == "refund.updated":
            refund = self._refund(obj)
            return WebhookEvent(
                id=event["id"],
                type=kind,
                refund_id=refund.id,
                payment_id=refund.payment_id,
                amount=refund.amount,
                status=refund.status,
            )
        return WebhookEvent(id=event["id"], type="ignored")
