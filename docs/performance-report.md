# Performance report

## Test 1: browsing and guest carts (k6)
- Date: 2026-12-26
- Script: `loadtest/browse_and_cart.js`, 60 seconds, 15 virtual users browsing
  (list sorted by price, search, product page) and 5 adding to a guest cart and quoting.
- Environment: one 4 vCPU, 15 GB container running PostgreSQL 16, Redis 7, Gunicorn
  (4 sync workers) and k6 together. Demo catalog of 6 products and 13 variants
  (`flask seed-demo`). Rate limiting turned off for the single load generator.
  No Nginx in front.

| Run | Requests | Throughput | Avg | p95 | Max | Errors |
|---|---|---|---|---|---|---|
| 1 s pause per iteration | 3,207 | 52 req/s | 13.5 ms | 22.1 ms | 108 ms | 0% |
| No pause | 30,554 | 508 req/s | 39.0 ms | 46.4 ms | 148 ms | 0% |

## Query efficiency
`test_product_listing_has_no_n_plus_one` checks that the product list runs the same
number of queries for 3 and for 15 products.

## Limitations
- The catalog is tiny; search and sorting on tens of thousands of products are not measured.
- Load generator, database and app shared the same CPUs, which lowers the numbers.
- Checkout and payment were not load tested.
- These numbers do not show how many users the system supports in production.
