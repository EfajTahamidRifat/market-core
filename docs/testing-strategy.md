# Testing strategy

Tests run against real PostgreSQL because stock, coupons and payments depend on its
locks and constraints. Each test starts with empty tables (TRUNCATE after each test).
The payment provider is a fresh `FakeProvider` per test; Stripe-specific code is tested
offline with signed payloads and a stub client.

Run locally:
```bash
createdb market_test   # once
pytest --cov
```
Browser tests: see the README; CI uploads their screenshots as an artifact.

| Layer | Files | What it covers |
|---|---|---|
| Unit | `test_platform.py`, parts of others | money rounding, state machine, discounts, config safety |
| Integration (HTTP + DB) | `test_identity.py`, `test_catalog_inventory.py`, `test_cart_customers.py`, `test_orders_refunds.py`, `test_admin_settings.py`, `test_reviews_notifications.py` | every endpoint group, with permissions |
| Payments | `test_checkout_payments.py`, `test_stripe_provider.py` | checkout, webhooks, reconciliation, refunds, Stripe mapping |
| Adversarial | mostly `test_checkout_payments.py` | see below |
| Web UI (HTTP + DB) | `test_web.py` | pages render, CSP has no inline sources, CSRF required, sign-in and redirects, staff-only admin, full purchase with the test payment |
| Browser (Playwright) | `e2e/test_storefront.py` | home, listing, product swatches, bag, register, address, checkout, payment, admin order, mobile menu, reduced motion, no CSP errors |
| Contract | `test_platform.py` | every route in OpenAPI, committed spec up to date, auth matrix |
| Performance guard | `test_platform.py` | product list query count does not grow with results |
| Load | `loadtest/browse_and_cart.js` (k6) | browsing and cart throughput |

## Adversarial cases required by the brief
| Case | Test |
|---|---|
| Two customers buying the last item | `test_two_customers_buying_the_last_unit` |
| Duplicate payment webhooks | `test_duplicate_webhook_is_processed_once`, `test_same_payment_succeeded_twice_with_different_event_ids` |
| Modified browser prices | `test_modified_browser_price_is_ignored`, `test_expected_total_mismatch_stops_checkout` |
| Unauthorized admin requests | `test_every_permission_route_refuses_customers_and_anonymous` |
| Invalid order state transitions | `test_invalid_transition_is_rejected`, `test_state_machine_has_no_way_out_of_terminal_states` |
| Expired sessions | `test_expired_token_is_rejected` |
| Repeated checkout requests | `test_repeated_checkout_with_same_key_returns_same_order` |
| Failed background jobs | `test_notification_failure_is_recorded_then_marked_failed`, `test_send_notification_task_retries_on_failure` |
| Payment success with a delayed webhook | `test_delayed_webhook_after_expiry_*`, `test_expiry_honours_payment_that_succeeded_without_webhook`, `test_reconciliation_finds_success_when_webhook_never_arrives` |
| Database interruption during checkout | `test_database_failure_during_checkout_leaves_nothing_behind` |

## Not covered yet
- Browser tests run on Chromium only, and only in CI (they need a running server).
- A live Stripe test-mode run (needs test keys).
