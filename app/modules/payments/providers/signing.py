"""Stripe-compatible webhook signatures (`Stripe-Signature: t=<ts>,v1=<hmac>`).

Used by the fake provider so tests exercise the same verification rules as production:
an HMAC-SHA256 over "<timestamp>.<payload>" and a 5 minute replay window.
"""

from __future__ import annotations

import hashlib
import hmac
import time

from app.modules.payments.providers.base import WebhookVerificationError

TOLERANCE_SECONDS = 300


def sign(payload: bytes, secret: str, timestamp: int | None = None) -> str:
    ts = int(time.time()) if timestamp is None else timestamp
    mac = hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
    return f"t={ts},v1={mac}"


def verify(payload: bytes, header: str | None, secret: str, now: int | None = None) -> None:
    if not secret:
        raise WebhookVerificationError("Webhook secret is not configured")
    if not header:
        raise WebhookVerificationError("Missing signature header")
    parts: dict[str, list[str]] = {}
    for item in header.split(","):
        key, _, value = item.strip().partition("=")
        parts.setdefault(key, []).append(value)
    try:
        ts = int(parts["t"][0])
    except (KeyError, ValueError, IndexError) as exc:
        raise WebhookVerificationError("Malformed signature header") from exc
    current = int(time.time()) if now is None else now
    if abs(current - ts) > TOLERANCE_SECONDS:
        raise WebhookVerificationError("Signature timestamp outside the tolerance window")
    expected = hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, sig) for sig in parts.get("v1", [])):
        raise WebhookVerificationError("Signature does not match")
