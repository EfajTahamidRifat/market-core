# ADR 0005: Payment provider abstraction with Stripe

Status: accepted

## Decision
Orders talk to a `PaymentProvider` interface (`payments/providers/base.py`) with two
adapters: `StripeProvider` (PaymentIntents) and `FakeProvider` (tests and local work,
refused in production by config validation).

- Checkout creates a PaymentIntent with idempotency key `order-<number>-payment` after
  the order transaction commits, so no lock is held during the network call.
- The browser confirms the PaymentIntent with Stripe.js; the server never sees card data.
- Only a webhook with a valid `Stripe-Signature` (5 minute tolerance) or a direct
  `retrieve` call during reconciliation can mark a payment succeeded.
- Webhook event ids are unique in `payment_events`; duplicates are acknowledged and ignored.
- The succeeded amount and currency must equal the order's, or the payment is held as `review`.
- Refunds are committed as `pending` first and sent with key `refund-<order>-<id>`,
  so a crash and retry never refunds twice.

## Why Stripe
Requested by the project owner. Note: Stripe does not open accounts for businesses
registered in Bangladesh; going live needs an entity in a supported country.
See `known-limitations.md`.
