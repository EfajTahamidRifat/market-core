# Market Core

An open-source backend for a single-vendor online store, built with Flask, PostgreSQL,
Redis, Celery and Stripe.

**Status:** the backend is implemented and tested (151 tests, 90% line coverage).
It has not been deployed to production or independently audited. The storefront and
admin web UI are planned next.

## What it does
- Accounts with email confirmation, password reset, lockout and role-based staff access
- Catalog with categories, variants, scheduled sale prices, images and full-text search
- Stock control that cannot oversell, with reservations that expire
- Persistent carts (including guest carts), coupons, shipping rates and tax
- Checkout with idempotency keys and server-side pricing
- Stripe PaymentIntents with signed webhooks, reconciliation and idempotent refunds
- Order lifecycle as an explicit state machine, shipments with tracking, refunds
- Reviews from verified buyers, wishlists, transactional emails
- Sales analytics and an audit log of staff actions
- JSON logs, request ids, Prometheus metrics, health checks, optional Sentry

## Architecture
A modular monolith: one Flask app with a module per domain under `app/modules/`, plus
Celery workers for background jobs. See [system architecture](docs/system-architecture.md),
the [ER diagram](docs/er-diagram.md) and the [decision records](docs/architecture-decisions/).

```mermaid
flowchart LR
  Client --> Nginx --> Web[Flask + Gunicorn] --> PostgreSQL
  Web --> Redis --> Worker[Celery worker]
  Web <--> Stripe
```

## Quick start (Docker)
```bash
cp .env.example .env
docker compose up -d --build
docker compose run --rm web flask create-admin --email admin@example.com
docker compose run --rm web flask seed-demo     # optional demo catalog
curl http://localhost:8000/readyz
```
API document: http://localhost:8000/api/v1/openapi.json

## Local development
Requirements: Python 3.11+, PostgreSQL 16, Redis 7.
```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env                 # edit DATABASE_URL if needed
createdb market && createdb market_test
flask db upgrade
flask seed-roles
flask run --port 8000
celery -A app.tasks worker --loglevel=INFO     # second terminal
celery -A app.tasks beat --loglevel=INFO       # third terminal
```
With `PAYMENT_PROVIDER=fake` no Stripe account is needed. For Stripe test mode set
`PAYMENT_PROVIDER=stripe` with test keys and forward webhooks with
`stripe listen --forward-to localhost:8000/api/v1/payments/webhook`.

## Tests and checks
```bash
pytest --cov          # needs the market_test database
ruff check . && ruff format --check .
mypy app
bandit -q -r app
pip-audit -r requirements.txt
```
Load test: `k6 run -e BASE_URL=http://localhost:8000 loadtest/browse_and_cart.js`
(see [performance report](docs/performance-report.md)).

## Documentation
| Topic | File |
|---|---|
| Requirements | [docs/requirements.md](docs/requirements.md) |
| API conventions and checkout flow | [docs/api-specification.md](docs/api-specification.md) |
| OpenAPI document | [docs/openapi.json](docs/openapi.json) |
| Database | [docs/database-design.md](docs/database-design.md) |
| Security | [threat model](docs/security-threat-model.md), [review](docs/security-review.md) |
| Testing | [strategy](docs/testing-strategy.md), [results](docs/test-results.md) |
| Operations | [deployment](docs/deployment-guide.md), [backups](docs/backup-and-recovery.md), [incidents](docs/incident-response.md), [maintenance](docs/maintenance-guide.md) |
| Limits | [docs/known-limitations.md](docs/known-limitations.md) |
| Progress | [docs/progress.md](docs/progress.md) |

## Configuration
All settings come from environment variables; see [.env.example](.env.example).
Production refuses to start with a weak `SECRET_KEY`, without Stripe keys, without an
HTTPS base URL, or with in-memory rate limiting.

## Contributing and security
See [CONTRIBUTING.md](CONTRIBUTING.md). Report vulnerabilities privately as described in
[SECURITY.md](SECURITY.md).

## License
[Apache-2.0](LICENSE)
