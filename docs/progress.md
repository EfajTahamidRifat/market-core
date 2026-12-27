# Engineering progress

Last updated: 2026-12-27

## Completed
- Backend for all 17 domains in the brief, with service layers and explicit transactions.
- Initial Alembic migration; CI checks models and migrations match.
- Stripe PaymentIntents adapter, signed webhooks, idempotency, reconciliation, refunds.
- 151 backend tests, including the adversarial cases.
- Docker, Compose, Nginx, CI (lint, types, bandit, pip-audit, tests, image build).
- Documentation in `docs/`.
- Server-rendered storefront for a clothing brand (home, collections, product, bag,
  checkout, account) and a separate admin console.
- Cookie sessions with CSRF, strict CSP for HTML, friendly HTML error pages.
- Demo clothing catalog with drawn product pictures.
- 17 web tests and 5 Playwright browser journeys in CI with screenshots.

## In progress
- Design polish from the owner's reference video, when it arrives.

## Failed tests
- None at this date.

## Outstanding risks
- Pillow CVE without a fix (mitigated).
- Production path for Stripe from Bangladesh (needs a supported-country entity).
- Deployment and restore not rehearsed.

## Next
1. Refine the storefront design from the owner's reference video.
2. Stripe test-mode run with real test keys and the Stripe CLI webhook forwarder.
3. Staging deployment, ZAP baseline run, backup restore rehearsal.
