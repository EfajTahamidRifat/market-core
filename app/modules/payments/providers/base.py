"""The payment provider interface. The rest of the system only talks to this, so the
provider can be swapped (or faked in tests) without touching order logic."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


class PaymentProviderError(Exception):
    """The provider call failed. `retryable` is True for timeouts and 5xx errors."""

    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


class WebhookVerificationError(Exception):
    pass


@dataclass
class ProviderPayment:
    id: str
    status: str  # requires_payment | processing | succeeded | failed | canceled
    amount: int
    currency: str
    client_secret: str | None = None
    last_error: str | None = None


@dataclass
class ProviderRefund:
    id: str
    status: str  # pending | succeeded | failed | canceled
    amount: int
    payment_id: str | None = None


@dataclass
class WebhookEvent:
    id: str
    type: str  # payment.succeeded | payment.failed | payment.canceled | payment.processing |
    #            refund.updated | ignored
    payment_id: str | None = None
    refund_id: str | None = None
    amount: int | None = None
    currency: str | None = None
    status: str | None = None
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


class PaymentProvider(Protocol):
    name: str

    def create_payment(
        self,
        *,
        amount: int,
        currency: str,
        idempotency_key: str,
        metadata: dict[str, str],
        receipt_email: str | None,
    ) -> ProviderPayment: ...

    def retrieve_payment(self, payment_id: str) -> ProviderPayment: ...

    def cancel_payment(self, payment_id: str) -> ProviderPayment: ...

    def create_refund(
        self, *, payment_id: str, amount: int, idempotency_key: str, metadata: dict[str, str]
    ) -> ProviderRefund: ...

    def retrieve_refund(self, refund_id: str) -> ProviderRefund: ...

    def parse_webhook(self, payload: bytes, signature_header: str | None) -> WebhookEvent: ...
