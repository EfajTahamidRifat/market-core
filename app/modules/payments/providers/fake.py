"""An in-process payment provider for development and tests.

It never moves money. Production refuses to start with it (see config validation).
Payments start as `requires_payment`; tests and local tools complete them by sending a
signed webhook, the same way Stripe would.
"""

from __future__ import annotations

import json
import secrets
import threading
from dataclasses import replace

from app.modules.payments.providers.base import (
    PaymentProviderError,
    ProviderPayment,
    ProviderRefund,
    WebhookEvent,
    WebhookVerificationError,
)
from app.modules.payments.providers.signing import verify


class FakeProvider:
    name = "fake"

    def __init__(self, webhook_secret: str):
        self.webhook_secret = webhook_secret
        self.payments: dict[str, ProviderPayment] = {}
        self.refunds: dict[str, ProviderRefund] = {}
        self._idem: dict[str, str] = {}
        self._lock = threading.Lock()
        self.fail_next: str | None = None  # "create" | "refund" | "cancel" to simulate errors

    def _maybe_fail(self, op: str) -> None:
        if self.fail_next == op:
            self.fail_next = None
            raise PaymentProviderError(f"Simulated {op} failure", retryable=True)

    def create_payment(self, *, amount, currency, idempotency_key, metadata, receipt_email):
        self._maybe_fail("create")
        with self._lock:
            if idempotency_key in self._idem:
                return self.payments[self._idem[idempotency_key]]
            pid = f"pi_fake_{secrets.token_hex(8)}"
            payment = ProviderPayment(
                id=pid,
                status="requires_payment",
                amount=amount,
                currency=currency,
                client_secret=f"{pid}_secret_{secrets.token_hex(8)}",
            )
            self.payments[pid] = payment
            self._idem[idempotency_key] = pid
            return payment

    def retrieve_payment(self, payment_id):
        try:
            return self.payments[payment_id]
        except KeyError as exc:
            raise PaymentProviderError("No such payment") from exc

    def cancel_payment(self, payment_id):
        self._maybe_fail("cancel")
        payment = self.retrieve_payment(payment_id)
        if payment.status == "succeeded":
            raise PaymentProviderError("Payment already succeeded")
        self.payments[payment_id] = replace(payment, status="canceled")
        return self.payments[payment_id]

    def create_refund(self, *, payment_id, amount, idempotency_key, metadata):
        self._maybe_fail("refund")
        with self._lock:
            if idempotency_key in self._idem:
                return self.refunds[self._idem[idempotency_key]]
            payment = self.retrieve_payment(payment_id)
            if payment.status != "succeeded":
                raise PaymentProviderError("Payment has not succeeded")
            rid = f"re_fake_{secrets.token_hex(8)}"
            refund = ProviderRefund(
                id=rid, status="succeeded", amount=amount, payment_id=payment_id
            )
            self.refunds[rid] = refund
            self._idem[idempotency_key] = rid
            return refund

    def retrieve_refund(self, refund_id):
        try:
            return self.refunds[refund_id]
        except KeyError as exc:
            raise PaymentProviderError("No such refund") from exc

    # --- test helpers ------------------------------------------------------

    def mark(self, payment_id: str, status: str) -> None:
        self.payments[payment_id] = replace(self.payments[payment_id], status=status)

    def parse_webhook(self, payload: bytes, signature_header: str | None) -> WebhookEvent:
        verify(payload, signature_header, self.webhook_secret)
        try:
            data = json.loads(payload)
            return WebhookEvent(**data)
        except (ValueError, TypeError) as exc:
            raise WebhookVerificationError("Malformed event payload") from exc
