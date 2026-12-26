# System architecture

Market Core is a modular monolith: one Flask application split into domain modules,
plus Celery workers that run the same code for background jobs.

```mermaid
flowchart LR
  Browser -->|HTTPS| Nginx
  Nginx -->|/media| Uploads[(Upload volume)]
  Nginx --> Web[Gunicorn + Flask]
  Web --> PG[(PostgreSQL)]
  Web --> Redis[(Redis)]
  Web -->|PaymentIntents, refunds| Stripe
  Stripe -->|signed webhooks| Nginx
  Beat[Celery beat] --> Redis
  Redis --> Worker[Celery worker]
  Worker --> PG
  Worker -->|SMTP| Mail[Mail server]
  Worker --> Stripe
```

## Modules (`app/modules/`)
| Module | Owns |
|---|---|
| identity | users, roles, permissions, access tokens, one-time tokens, auth |
| customers | profiles, addresses |
| catalog | categories, products, variants, images |
| pricing | unit price and sale window rules |
| inventory | stock levels, reservations, movement ledger |
| cart | carts and cart lines |
| promotions | coupons, campaigns, redemptions |
| shipping | shipping methods, shipments, tax rates |
| checkout | quotes and placing orders, expiring unpaid orders |
| orders | orders, items, status history, fulfilment |
| payments | provider adapters, payments, webhook events, reconciliation, idempotency |
| refunds | refund requests and provider refunds |
| reviews | reviews and wishlists |
| notifications | email queue and delivery |
| analytics | sales reports |
| audit | audit log |
| system, docs | health, metrics, OpenAPI document |

Each module has `models.py`, `service.py` (business logic and transactions) and
`api.py` (HTTP). Modules call each other's services, not each other's tables, with one
deliberate exception: read-only reporting queries in `analytics`.

## Request path
`endpoint` decorator (`app/common/api.py`) → authentication and permission check →
Pydantic validation of body and query → service function → JSON response. Errors use
one format: `{"error": {"code", "message", "details"}}`. Any error rolls back the session.

## Transactions
Services own their transactions and commit explicitly. Payment provider calls happen
outside database locks. See ADR 0004 and ADR 0005 and the comments at the top of
`checkout/service.py`, `payments/service.py` and `refunds/service.py`.

## Background jobs (`app/tasks.py`)
| Job | Schedule | Purpose |
|---|---|---|
| send_notification | on demand, after commit | send one email, retry with backoff |
| retry_notifications | every 2 min | re-queue emails left pending |
| expire_reservations | every minute | cancel unpaid orders past their reservation |
| reconcile_payments | every 5 min | ask Stripe about open payments and pending refunds |
| purge_expired_tokens | daily 03:17 UTC | delete old tokens |
