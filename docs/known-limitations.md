# Known limitations

## Product scope
- No guest checkout: customers must sign in and confirm their email.
- One currency per store; no currency conversion.
- Shipping rates are configured by hand; no carrier rate or label APIs.
- Tax is a flat rate per country or region; no tax service integration and no
  tax-inclusive pricing.
- Restocking on refund is all-or-nothing and only for full refunds.
- A product's options are free-form key/value pairs on each variant; there is no
  option-matrix editor.
- Search uses PostgreSQL full-text with the `simple` configuration (no stemming or
  typo tolerance).

## Storefront and admin UI
- Demo product pictures are drawn shapes, not photos. Real photos must be uploaded.
- Signed-out visitors may see catalog changes up to 30 seconds late (page cache).
- The UI is in English only and has no right-to-left layout.
- Browser tests run in CI on Chromium only; Firefox and Safari are not tested.
- The design has not had an accessibility audit with assistive technology users.
- No live Stripe Payment Element run yet; the payment page is tested with the fake
  provider only.

## Payments
- Stripe does not open accounts for businesses registered in Bangladesh. Going live
  needs a legal entity in a country Stripe supports (for example through Stripe Atlas).
- Only card-style flows via PaymentIntents with automatic payment methods. No saved
  cards, no manual capture, no disputes handling beyond logging the events.
- No live Stripe test-mode run has been done yet; the adapter is tested offline.
- If a coupon's usage limit is reached while an order is still unpaid and that order
  later pays after expiring, the use is still counted (the customer paid the discounted
  price), so the limit can be exceeded by that order.

## Operations
- Deployment, backup and restore steps are written but not yet rehearsed on a server.
- The Docker image builds in CI; the full Compose stack has not been started on a server yet.
- OWASP ZAP baseline workflow exists but has not been run.
- Load testing ran on one shared 4 vCPU machine with a 12-product catalog, without
  Nginx or Docker (`performance-report.md`). It is not a test of millions of users.
- Pillow CVE-2026-137940 has no fixed release; mitigated as described in `security-review.md`.

## Status
Implemented and tested. Not verified in staging, not deployed in production, not
independently audited.
