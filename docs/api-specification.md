# API specification

The complete, machine-readable contract is `docs/openapi.json` (OpenAPI 3.1), also served
at `GET /api/v1/openapi.json`. It is generated from the code (ADR 0007) and a test fails
if the committed file is out of date. This page covers the rules shared by all endpoints.

## Basics
- Base path: `/api/v1`. Breaking changes will go under `/api/v2`; additive changes
  (new fields, new endpoints) stay in v1.
- JSON in and out. Request bodies must be `Content-Type: application/json`, except image
  upload (`multipart/form-data`).
- Amounts are integers in minor units (cents). `currency` is returned where relevant.
- Timestamps are ISO 8601 in UTC.

## Authentication
- `POST /auth/login` returns `access_token`. Send `Authorization: Bearer <token>`.
- Customer endpoints need any signed-in user. Admin endpoints need a permission, listed
  in the OpenAPI document as `x-required-permission`.
- Guests use carts through the `X-Cart-Token` header returned when the cart is created.

## Errors
```json
{"error": {"code": "out_of_stock", "message": "Not enough stock ...", "details": {"variant_id": 7}}}
```
| Status | Meaning |
|---|---|
| 400 | Malformed request (for example a webhook with a bad signature) |
| 401 | Not signed in, token expired or revoked |
| 403 | Signed in without the needed permission, or email not confirmed for checkout |
| 404 | Not found, or not yours |
| 409 | Conflict: duplicate slug or SKU, price changed, checkout already running |
| 422 | Validation error or business rule violation (`code` says which) |
| 429 | Rate limited |
| 503 | Payment provider unavailable |

## Lists
`?page=1&per_page=20` (max 100). Responses: `{"items": [...], "page", "per_page", "total"}`.

## Rate limits (per client IP)
Login 10/min, register 10/hour, password reset 5/hour, checkout 20/min, cart writes
120/min, default 300/min. Nginx adds its own limits in front.

## Checkout flow
1. Add items: `POST /cart/items`. Preview totals: `POST /cart/quote`.
2. `POST /checkout` with `address_id`, `shipping_method`, optional `coupon_code`,
   optional `expected_total`, and an `Idempotency-Key` header (8-100 characters).
   The response has the order and `payment_client_secret`.
3. The browser confirms payment with Stripe.js using the client secret.
4. Stripe calls `POST /payments/webhook`. The order becomes `paid`.
5. The client polls `GET /orders/{number}/payment` or `GET /orders/{number}`.
   If payment failed, the same client secret can be used again until the order expires.

Repeating step 2 with the same key returns the same order (`"replayed": true`).
The same key with a different body returns 422 `idempotency_key_reused`.

## Order statuses
`pending → payment_pending → paid → processing → shipped → delivered`, plus
`cancelled`, `refund_pending` and `refunded`. The allowed moves are in
`app/modules/orders/state.py`.

## Webhook
`POST /api/v1/payments/webhook` with header `Stripe-Signature`. Configure these Stripe
events: `payment_intent.succeeded`, `payment_intent.payment_failed`,
`payment_intent.canceled`, `payment_intent.processing`, `refund.created`,
`refund.updated`, `refund.failed`.
