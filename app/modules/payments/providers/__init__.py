"""Provider selection. One provider instance per app."""

from __future__ import annotations

from flask import current_app

from app.modules.payments.providers.base import PaymentProvider


def get_provider() -> PaymentProvider:
    ext = current_app.extensions
    if "payment_provider" not in ext:
        cfg = current_app.config
        if cfg["PAYMENT_PROVIDER"] == "stripe":
            from app.modules.payments.providers.stripe_provider import StripeProvider

            ext["payment_provider"] = StripeProvider(
                cfg["STRIPE_SECRET_KEY"], cfg["STRIPE_WEBHOOK_SECRET"]
            )
        else:
            from app.modules.payments.providers.fake import FakeProvider

            ext["payment_provider"] = FakeProvider(cfg["STRIPE_WEBHOOK_SECRET"] or "dev-webhook")
    return ext["payment_provider"]


def set_provider(provider: PaymentProvider) -> None:
    current_app.extensions["payment_provider"] = provider
