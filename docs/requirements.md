# Requirements

Market Core is the backend for a single-vendor online store. This file lists what the
backend does today. The storefront and admin web pages are planned and not built yet.

## Customers
- Register, confirm email, sign in, sign out, reset and change password.
- Keep a profile and an address book (up to 20 addresses, one default).
- Browse active products by category (including subcategories), search by text,
  filter by brand, price and stock, and sort by relevance, newest, price or name.
- Products have variants (SKU, options such as size or colour, price, compare-at price,
  scheduled sale price) and images.
- Persistent cart for signed-in customers; token-based cart for guests that merges
  into the account cart after sign-in.
- Wishlist.
- Reviews from verified buyers only (a delivered order containing the product),
  visible after staff approval.
- Coupons (percent, fixed amount, free shipping) with dates, minimum subtotal,
  total and per-customer limits, optionally grouped in a campaign.
- Shipping cost per method (base rate, per extra item, free over an amount, country list).
- Tax by country or region in basis points, optionally on shipping.
- Checkout from the cart with a confirmed email and an `Idempotency-Key` header.
- Card payment through Stripe PaymentIntents. Card data goes from the browser to Stripe.
- Order history, order detail with status history and tracking, payment status and
  retry, cancellation before payment, refund requests.
- Emails for verification, password reset and change, order confirmed, shipped,
  delivered, cancelled, refund issued and refund rejected.

## Staff
- Role-based access: `admin`, `manager`, `catalog_manager`, `support`, each a set of
  permissions (see `app/modules/identity/permissions.py`).
- Manage categories, products, variants, images, stock (adjustments, thresholds, history).
- Manage orders: process, ship with tracking, deliver, cancel (paid orders are refunded).
- Manage refunds: approve (optionally restock), reject, issue directly.
- Manage customers (search, disable, enable), coupons, campaigns, shipping methods and
  tax rates, review moderation, staff roles.
- Sales analytics (summary, daily series, top products) and an audit log.

## Business rules enforced on the server
- Prices, discounts, shipping and tax are computed by the server; client values are ignored.
- Stock cannot be oversold; reservations expire after `RESERVATION_TTL_MINUTES` (30).
- Orders follow an explicit state machine; invalid moves are refused.
- Only a verified provider webhook or a direct provider query can mark a payment paid.
- Orders keep their own copy of product names, SKUs, prices and the shipping address.

## Non-functional
- PostgreSQL, Redis, Celery; runs in Docker behind Nginx on a Linux server.
- Structured JSON logs, request ids, Prometheus metrics, optional Sentry.
- Automated tests run against real PostgreSQL in CI.

## Out of scope for now
- HTML storefront and admin UI (planned from a design reference).
- Guest checkout, multi-currency, multi-vendor, gift cards, subscriptions, inventory
  across multiple warehouses, real carrier rate APIs.
