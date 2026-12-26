"""Plain-text email templates. Values are inserted with str.format on a fixed template,
never by evaluating user input."""

from __future__ import annotations

TEMPLATES: dict[str, tuple[str, str]] = {
    "verify_email": (
        "Confirm your email for {store}",
        "Hi {name},\n\nConfirm your email by opening this link:\n{link}\n\n"
        "The link expires in 24 hours. If you did not sign up, ignore this email.",
    ),
    "password_reset": (
        "Reset your {store} password",
        "Hi {name},\n\nReset your password with this link:\n{link}\n\n"
        "The link expires in 30 minutes. If you did not ask for this, ignore this email.",
    ),
    "password_changed": (
        "Your {store} password was changed",
        "Hi {name},\n\nYour password was just changed. If this was not you, reset it now.",
    ),
    "order_confirmed": (
        "Order {order_number} confirmed",
        "Hi {name},\n\nThanks for your order {order_number}. Total paid: {total}.\n"
        "We will email you when it ships.",
    ),
    "order_shipped": (
        "Order {order_number} has shipped",
        "Hi {name},\n\nYour order {order_number} has shipped with {carrier}.\n"
        "Tracking number: {tracking_number}",
    ),
    "order_delivered": (
        "Order {order_number} was delivered",
        "Hi {name},\n\nYour order {order_number} was marked as delivered.",
    ),
    "order_cancelled": (
        "Order {order_number} was cancelled",
        "Hi {name},\n\nYour order {order_number} was cancelled. Reason: {reason}",
    ),
    "refund_issued": (
        "Refund for order {order_number}",
        "Hi {name},\n\nWe refunded {amount} for order {order_number}. "
        "It can take 5 to 10 business days to appear.",
    ),
    "refund_rejected": (
        "Refund request for order {order_number}",
        "Hi {name},\n\nWe could not approve your refund request for order {order_number}.\n"
        "Note: {note}",
    ),
}


class _SafeDict(dict):
    def __missing__(self, key: str) -> str:
        return ""


def render(template: str, context: dict) -> tuple[str, str]:
    subject, body = TEMPLATES[template]
    values = _SafeDict({k: str(v) for k, v in context.items()})
    return subject.format_map(values), body.format_map(values)
