# ADR 0003: Money as integers in minor units

Status: accepted

## Decision
Every amount is a `BIGINT` in the currency's minor unit (cents for USD). One store
currency, set by `STORE_CURRENCY`. Percentages are basis points (750 = 7.5%) or whole
percent for coupons. Rounding uses integer half-up (`app/common/money.py`).

## Why
Floats cannot represent cents exactly. Decimals work but integers match Stripe's API
and make database check constraints simple, for example
`grand_total = subtotal - discount_total + shipping_total + tax_total` on `orders`.

## Consequences
Clients format amounts for display. Zero-decimal currencies (JPY and others) are
supported by the formatter but have not been tested end to end.
