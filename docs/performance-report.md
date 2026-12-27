# Performance report

## Test 2: full storefront mix under rising load (k6)
- Date: 2026-12-27
- Script: `loadtest/storefront_mix.js` with shoppers from `python -m loadtest.prepare`.
  Visitors arrive at a rising rate (a quarter of the peak for 1 minute, half for 1 minute,
  then the peak for 1 more minute, then held). Each visitor does one of:
  - 70%: home, a category sorted by price, a search, and a product page (4 HTML pages)
  - 20%: a product page and add to bag (with the CSRF token from the page)
  - 10%: signed-in API checkout: add to cart, then create an order with a payment
- Environment: one 4 vCPU, 15 GB container running PostgreSQL 16, Redis 7, Gunicorn
  (gthread, 4 threads per worker) and k6 together, so the load generator takes CPU from
  the app. Docker is not available in this container, so Nginx was not in front.
  12 products, 105 variants. Rate limiting off for the single load generator.
  Fake payment provider (no calls to Stripe).

### Before and after the fixes
| Version | Peak visitors/s | Requests | Avg rate | Pages p95 | Checkout p95 | Errors |
|---|---|---|---|---|---|---|
| Before (3 sync workers) | 200 | 30,583 | 127 req/s | 15.3 s | 15.4 s | 0% |
| Fewer queries (3 gthread workers) | 200 | 47,678 | 209 req/s | 8.2 s | 8.3 s | 0% |
| Plus page cache, 3 workers | 160 | 113,320 | 377 req/s | 114 ms | 288 ms | 0% |
| Plus page cache, 3 workers | 240 | 113,385 | 463 req/s | 1.7 s | 1.8 s | 0% |
| Plus page cache, 4 workers | 200 | 98,238 | 409 req/s | 160 ms | 426 ms | 0% |

"Avg rate" is over the whole run, including the ramp. At the 200 visitors/s peak the
server handled about 700 requests a second. About 15,000 orders were created across the
runs without a failed request.

### What was slow and what changed
1. Every page loaded the category menu three times (header, menu, footer), and the home
   page loaded each category's products one by one: 50 queries for the home page and 21
   for a product page. They now use 7 and 11. Category menus are cached for
   `CATALOG_CACHE_SECONDS` (default 60).
2. Gunicorn workers were sync, so a worker sat idle while waiting for the database. The
   image now runs gthread workers with 4 threads; `WEB_CONCURRENCY` sets the number of
   workers (default 3, about one per CPU core is a good start).
3. Rendering templates took most of the remaining time. Pages for signed-out visitors
   (home, categories, search results, product pages) are now cached in Redis for
   `PAGE_CACHE_SECONDS` (default 30). Each visitor still gets their own CSRF token and
   bag count. Signed-in pages are never cached.

Where it breaks now: at about 240 visitors arriving per second on this machine, the app
processes use all CPU and response times climb to 1 to 2 seconds. Nothing fails; requests
queue.

### What it would take to go further
These numbers are for one small machine that also runs the database and the load test.
To serve much more traffic:
- Run several app servers (4 to 8 vCPU each) behind a load balancer. The app keeps no
  state in memory that matters, so this works as is. Each 4 vCPU server should handle
  roughly 700 requests a second of this mix.
- Move PostgreSQL to its own server (or a managed database) with enough RAM to keep the
  catalog in memory, and add a read replica if catalog reads grow.
- Serve `/static` and `/media` from a CDN.
- Keep one Redis for sessions, rate limits, the page cache and Celery (or split them
  when busy).
- Re-run this test from separate load machines against a staging copy before launch.

Simulating millions of users was not done and is not possible on this machine.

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
- Test 1 did not cover checkout; Test 2 covers order creation but not the Stripe call
  or the webhook.
- These numbers do not show how many users the system supports in production.
