# Changelog

All notable changes are listed here. The format follows Keep a Changelog.

## [Unreleased]

### Added
- Flask backend with modules for identity, customers, catalog, pricing, inventory, cart,
  promotions, shipping and tax, checkout, orders, payments, refunds, reviews and
  wishlists, notifications, analytics and audit.
- Stripe PaymentIntents adapter with signed webhooks, reconciliation and idempotent refunds.
- Concurrency-safe stock reservations and coupon usage limits.
- OpenAPI 3.1 document generated from route metadata.
- Alembic migration for the initial schema.
- Docker image, Compose stack, Nginx config and CI workflows.
- 151 automated tests and a k6 load test.
- Engineering documentation in `docs/`.
- Server-rendered storefront and customer account with smooth, reduced-motion-aware
  animation, and a separate admin console.
- Cookie sessions, CSRF protection and a strict content security policy for HTML pages.
- Demo clothing catalog with drawn product pictures.
- Web tests and Playwright browser tests in CI.
