# ADR 0004: Stock reservations with conditional updates

Status: accepted

## Decision
Stock lives in `inventory_items (on_hand, reserved)` with the database check
`0 <= reserved <= on_hand`. Checkout reserves with one statement per variant:

```sql
UPDATE inventory_items SET reserved = reserved + :qty
WHERE variant_id = :id AND on_hand - reserved >= :qty
```

Zero rows updated means out of stock and the whole checkout transaction rolls back.
Variants are processed in id order to avoid deadlocks. On payment the reservation is
committed (`on_hand` and `reserved` both drop); on expiry or cancellation it is released.
Every change writes an `inventory_movements` row.

## Why
There is no read-then-write gap, so two buyers cannot both get the last unit. This is
tested with two concurrent checkouts in `tests/test_checkout_payments.py`.

## Consequences
Reserved stock is unavailable until the order is paid or expires
(`RESERVATION_TTL_MINUTES`, default 30). A payment that arrives after expiry tries to
reserve again; if stock is gone, the payment is refunded automatically.
