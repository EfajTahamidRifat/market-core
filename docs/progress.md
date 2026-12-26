# Engineering progress

Last updated: 2026-12-26

## Completed
- Backend for all 17 domains in the brief, with service layers and explicit transactions.
- Initial Alembic migration; CI checks models and migrations match.
- Stripe PaymentIntents adapter, signed webhooks, idempotency, reconciliation, refunds.
- 151 automated tests (90% line coverage), including the adversarial cases.
- Docker, Compose, Nginx, CI (lint, types, bandit, pip-audit, tests, image build).
- Documentation in `docs/`.

## In progress
- Nothing open in the backend.

## Failed tests
- None at this date.

## Outstanding risks
- Pillow CVE without a fix (mitigated).
- Production path for Stripe from Bangladesh (needs a supported-country entity).
- Deployment and restore not rehearsed.

## Next
1. HTML storefront and admin UI from the design reference (Jinja2, cookie sessions with CSRF).
2. Playwright end-to-end tests for the UI.
3. Stripe test-mode run with real test keys and the Stripe CLI webhook forwarder.
4. Staging deployment, ZAP baseline run, backup restore rehearsal.
