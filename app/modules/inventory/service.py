"""Concurrency-safe stock operations.

Each change is a single conditional UPDATE, so PostgreSQL's row lock serialises
concurrent buyers. A reservation only succeeds when `on_hand - reserved >= quantity`
at the moment of the update; there is no read-then-write gap that could oversell.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select, update

from app.common.errors import BusinessRuleViolation, NotFound
from app.extensions import db
from app.modules.inventory.models import InventoryItem, InventoryMovement, InventoryReservation


class OutOfStock(BusinessRuleViolation):
    code = "out_of_stock"


def get_item(variant_id: int) -> InventoryItem:
    item = db.session.get(InventoryItem, variant_id)
    if item is None:
        raise NotFound("No inventory record for this variant")
    return item


def ensure_item(variant_id: int) -> InventoryItem:
    item = db.session.get(InventoryItem, variant_id)
    if item is None:
        item = InventoryItem(variant_id=variant_id, on_hand=0, reserved=0, low_stock_threshold=5)
        db.session.add(item)
        db.session.flush()
    return item


def available_map(variant_ids: list[int]) -> dict[int, int]:
    if not variant_ids:
        return {}
    rows = db.session.execute(
        select(InventoryItem.variant_id, InventoryItem.on_hand - InventoryItem.reserved).where(
            InventoryItem.variant_id.in_(variant_ids)
        )
    ).all()
    found = {vid: int(avail) for vid, avail in rows}
    return {vid: found.get(vid, 0) for vid in variant_ids}


def adjust(variant_id: int, delta: int, reason: str, note: str = "", actor_id: int | None = None):
    """Change on-hand stock. Refuses to go below the reserved quantity."""
    if delta == 0:
        raise BusinessRuleViolation("Adjustment must not be zero")
    ensure_item(variant_id)
    result = db.session.execute(
        update(InventoryItem)
        .where(
            InventoryItem.variant_id == variant_id,
            InventoryItem.on_hand + delta >= InventoryItem.reserved,
        )
        .values(on_hand=InventoryItem.on_hand + delta)
        .returning(InventoryItem.on_hand)
    ).first()
    if result is None:
        raise BusinessRuleViolation(
            "Stock cannot drop below the quantity reserved by open orders",
            code="below_reserved",
        )
    db.session.add(
        InventoryMovement(
            variant_id=variant_id, delta_on_hand=delta, reason=reason, note=note, actor_id=actor_id
        )
    )
    return result[0]


def reserve(order_id: int, lines: list[tuple[int, int]], expires_at: datetime) -> None:
    """Reserve stock for every (variant_id, quantity) line, or raise OutOfStock.

    Lines are processed in variant-id order so two orders touching the same variants
    always lock rows in the same order (no deadlocks). Caller owns the transaction and
    must roll back on OutOfStock so earlier lines are undone.
    """
    merged: dict[int, int] = {}
    for variant_id, qty in lines:
        merged[variant_id] = merged.get(variant_id, 0) + qty
    for variant_id in sorted(merged):
        qty = merged[variant_id]
        result = db.session.execute(
            update(InventoryItem)
            .where(
                InventoryItem.variant_id == variant_id,
                InventoryItem.on_hand - InventoryItem.reserved >= qty,
            )
            .values(reserved=InventoryItem.reserved + qty)
        )
        if result.rowcount != 1:  # type: ignore[attr-defined]
            raise OutOfStock(
                "Not enough stock for one of the items", details={"variant_id": variant_id}
            )
        db.session.add(
            InventoryReservation(
                order_id=order_id, variant_id=variant_id, quantity=qty, expires_at=expires_at
            )
        )
        db.session.add(
            InventoryMovement(
                variant_id=variant_id, delta_reserved=qty, reason="reserve", order_id=order_id
            )
        )


def _active_reservations(order_id: int) -> list[InventoryReservation]:
    return list(
        db.session.execute(
            select(InventoryReservation)
            .where(
                InventoryReservation.order_id == order_id, InventoryReservation.status == "active"
            )
            .order_by(InventoryReservation.variant_id)
            .with_for_update()
        ).scalars()
    )


def release(order_id: int) -> int:
    """Return reserved stock to the pool. Safe to call more than once."""
    count = 0
    for res in _active_reservations(order_id):
        db.session.execute(
            update(InventoryItem)
            .where(InventoryItem.variant_id == res.variant_id)
            .values(reserved=InventoryItem.reserved - res.quantity)
        )
        res.status = "released"
        db.session.add(
            InventoryMovement(
                variant_id=res.variant_id,
                delta_reserved=-res.quantity,
                reason="release",
                order_id=order_id,
            )
        )
        count += 1
    return count


def commit(order_id: int) -> int:
    """Turn reservations into a sale: stock leaves on_hand and reserved together."""
    count = 0
    for res in _active_reservations(order_id):
        db.session.execute(
            update(InventoryItem)
            .where(InventoryItem.variant_id == res.variant_id)
            .values(
                on_hand=InventoryItem.on_hand - res.quantity,
                reserved=InventoryItem.reserved - res.quantity,
            )
        )
        res.status = "committed"
        db.session.add(
            InventoryMovement(
                variant_id=res.variant_id,
                delta_on_hand=-res.quantity,
                delta_reserved=-res.quantity,
                reason="sale",
                order_id=order_id,
            )
        )
        count += 1
    return count


def has_active_reservations(order_id: int) -> bool:
    return (
        db.session.execute(
            select(InventoryReservation.id)
            .where(
                InventoryReservation.order_id == order_id, InventoryReservation.status == "active"
            )
            .limit(1)
        ).first()
        is not None
    )


def restock_returned(order_id: int, lines: list[tuple[int, int]], actor_id: int | None) -> None:
    for variant_id, qty in sorted(lines):
        ensure_item(variant_id)
        db.session.execute(
            update(InventoryItem)
            .where(InventoryItem.variant_id == variant_id)
            .values(on_hand=InventoryItem.on_hand + qty)
        )
        db.session.add(
            InventoryMovement(
                variant_id=variant_id,
                delta_on_hand=qty,
                reason="return",
                order_id=order_id,
                actor_id=actor_id,
            )
        )
