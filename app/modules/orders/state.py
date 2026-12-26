"""The order state machine. Every status change goes through `transition`, which
rejects any move not listed here."""

from __future__ import annotations

from app.common.errors import BusinessRuleViolation

ORDER_STATUSES = [
    "pending",
    "payment_pending",
    "paid",
    "processing",
    "shipped",
    "delivered",
    "cancelled",
    "refund_pending",
    "refunded",
]

TRANSITIONS: dict[str, set[str]] = {
    "pending": {"payment_pending", "cancelled"},
    "payment_pending": {"paid", "cancelled"},
    "paid": {"processing", "refund_pending", "refunded", "cancelled"},
    "processing": {"shipped", "refund_pending", "refunded"},
    "shipped": {"delivered", "refund_pending"},
    "delivered": {"refund_pending", "refunded"},
    "refund_pending": {"refunded", "paid", "processing", "shipped", "delivered"},
    "cancelled": set(),
    "refunded": set(),
}

# Moves only the payment service may make, for a payment that arrives after the
# order expired and its stock could be reserved again.
SYSTEM_TRANSITIONS: set[tuple[str, str]] = {("cancelled", "paid")}

TERMINAL = {"cancelled", "refunded"}
REFUNDABLE = {"paid", "processing", "shipped", "delivered"}
CUSTOMER_CANCELLABLE = {"pending", "payment_pending"}


class InvalidTransition(BusinessRuleViolation):
    code = "invalid_transition"


def can_transition(current: str, target: str, *, system: bool = False) -> bool:
    if target in TRANSITIONS.get(current, set()):
        return True
    return system and (current, target) in SYSTEM_TRANSITIONS


def check_transition(current: str, target: str, *, system: bool = False) -> None:
    if target not in ORDER_STATUSES:
        raise InvalidTransition(f"Unknown status {target!r}")
    if not can_transition(current, target, system=system):
        raise InvalidTransition(
            f"An order cannot move from {current} to {target}",
            details={"from": current, "to": target},
        )
