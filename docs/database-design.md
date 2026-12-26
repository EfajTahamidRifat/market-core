# Database design

PostgreSQL 16. Schema is defined by the SQLAlchemy models in `app/modules/*/models.py`
and versioned by Alembic in `migrations/versions/`. `flask db check` in CI fails if
models and migrations differ.

## Conventions
- Primary keys: `BIGINT` identity columns. Customer-facing orders use a random
  `number` (`MC-` plus 10 characters) so ids are not guessable from the outside.
- Money: `BIGINT` minor units (ADR 0003). Rates: basis points.
- Time: `timestamptz`, always UTC (`app/common/time.py`).
- Constraint names follow one naming convention (`app/extensions.py`).
- Snapshots: orders copy product name, variant name, SKU, options, unit price,
  shipping method and address at checkout. Order rows never read current catalog data.

## Integrity enforced by the database
| Table | Rule |
|---|---|
| inventory_items | `on_hand >= 0`, `reserved >= 0`, `reserved <= on_hand` |
| orders | non-negative amounts, `discount_total <= subtotal`, `grand_total = subtotal - discount_total + shipping_total + tax_total`, `refunded_total <= grand_total`, status in the state list |
| order_items | `quantity > 0`, `line_total = unit_price * quantity` |
| product_variants | `price >= 0`, `compare_at_price > price`, `sale_price < price`, valid sale window, unique `sku` |
| coupons | kind in list, percent value <= 100, positive limits, unique `code` |
| coupon_redemptions | one per order (unique `order_id`) |
| payments | unique `provider_payment_id`, `amount > 0`, status in list |
| payment_events | unique `provider_event_id` (makes duplicate webhooks harmless) |
| idempotency_records | unique `(user_id, scope, key)` |
| reviews | one per `(product_id, user_id)`, rating 1 to 5 |
| addresses | at most one default per user (partial unique index) |
| users | unique `lower(email)` (functional index) |
| carts | one per user; guest carts identified by a unique token hash |

## Indexes worth knowing
- `products.search_vector`: generated `tsvector` with a GIN index for search.
- `inventory_reservations (expires_at) WHERE status = 'active'`: expiry job.
- `orders (user_id, created_at)`, `orders (status, created_at)`: order lists.
- `inventory_movements (variant_id, created_at)`: stock history.
- `audit_logs (entity_type, entity_id)`, `(created_at)`, `(action)`.

## Concurrency
- Stock: conditional `UPDATE` (ADR 0004).
- Coupons: `SELECT ... FOR UPDATE` on the coupon row while counting a use.
- Orders and payments: the order row is locked first, then the payment row, in every
  code path, to avoid deadlocks.
- Expiry job: `FOR UPDATE SKIP LOCKED`, so several workers can run it safely.
- Isolation level: PostgreSQL default (READ COMMITTED). The rules above do not depend
  on a stricter level.

See `er-diagram.md` for the tables and relationships.
