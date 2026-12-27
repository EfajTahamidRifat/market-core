# Market Core

An open-source single-vendor online store, built with Flask, PostgreSQL, Redis, Celery
and Stripe. It ships with a calm, animated storefront for a clothing brand and a separate
admin console, both rendered on the server with plain HTML, CSS and a little JavaScript.

**Status:** the backend, storefront and admin are implemented and tested (168 Python
tests and 5 browser journeys in CI). It has not been deployed to production or
independently audited. See [known limitations](docs/known-limitations.md).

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
- Storefront: home, collections, search, product pages with size and colour swatches,
  bag, checkout with Stripe's Payment Element, order tracking and a customer account
- Admin console: dashboard, products, variants, images, stock, orders, refunds,
  customers, coupons, shipping, tax, review moderation and the audit log
- Smooth scrolling and reveal motion that switches off for people who prefer reduced
  motion, a strict content security policy and no inline scripts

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
macOS or Linux:
```bash
cp .env.example .env
docker compose up -d --build
docker compose run --rm web flask seed-demo     # optional demo clothing catalog
docker compose run --rm web flask create-admin --email admin@example.com
```
Windows PowerShell:
```powershell
copy .env.example .env
docker compose up -d --build
docker compose run --rm web flask seed-demo
docker compose run --rm web flask create-admin --email admin@example.com
```
Run each command on its own line. `create-admin` asks for a password.

Store: http://localhost:8000 &middot; Admin: http://localhost:8000/admin &middot;
Health: http://localhost:8000/readyz &middot;
API document: http://localhost:8000/api/v1/openapi.json

New shoppers confirm their email before checkout. With the default console mail
backend the confirmation link is in the logs: `docker compose logs worker`.

## Local development
Requirements: Python 3.11+, PostgreSQL 16, Redis 7.
```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env                 # edit DATABASE_URL if needed
createdb market && createdb market_test
flask db upgrade
flask seed-demo                      # roles plus 12 demo clothing pieces
flask create-admin --email you@example.com
flask run --port 8000                # open http://localhost:8000
celery -A app.tasks worker --loglevel=INFO     # second terminal
celery -A app.tasks beat --loglevel=INFO       # third terminal
```
With `PAYMENT_PROVIDER=fake` no Stripe account is needed: the payment page shows a test
button that completes the order through the same signed webhook path Stripe uses. That
button only exists outside production and staging. New shoppers must confirm their email
before checkout; with `MAIL_BACKEND=console` and `APP_ENV=development` the email, with
its link, is printed in the Celery worker log. For Stripe test mode set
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
Browser tests (Playwright) run against a live server:
```bash
pip install -r requirements-e2e.txt && python -m playwright install chromium
E2E_BASE_URL=http://localhost:8000 E2E_ADMIN_PASSWORD=... pytest e2e
```
CI runs them on every push and uploads page screenshots as the `screenshots` artifact.

Load tests (k6; set `RATELIMIT_ENABLED=false` on a non-production copy):
```bash
python -m loadtest.prepare --users 2000 --out loadtest-users.json
k6 run -e BASE_URL=http://localhost:8000 -e USERS=loadtest-users.json -e PEAK=200 loadtest/storefront_mix.js
```
The older API-only test is `k6 run -e BASE_URL=http://localhost:8000 loadtest/browse_and_cart.js`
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
| Storefront and admin UI | [docs/web-ui.md](docs/web-ui.md) |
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
