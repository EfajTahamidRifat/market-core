// k6 load test: anonymous browsing, search, product pages and guest carts with quotes.
// Run against a seeded instance (`flask seed-demo`):
//   k6 run -e BASE_URL=http://localhost:8000 loadtest/browse_and_cart.js
// Rate limits are per IP, so a single load generator needs RATELIMIT_ENABLED=false
// on a non-production instance. Never point this at production.
import http from "k6/http";
import { check, sleep } from "k6";

const BASE = __ENV.BASE_URL || "http://localhost:8000";
const JSON_HEADERS = { "Content-Type": "application/json" };
// Seconds each virtual user waits between iterations. PAUSE=0 measures throughput.
const PAUSE = Number(__ENV.PAUSE ?? 1);

export const options = {
  scenarios: {
    browse: { executor: "constant-vus", vus: 15, duration: "60s", exec: "browse" },
    cart: { executor: "constant-vus", vus: 5, duration: "60s", exec: "cart" },
  },
  thresholds: {
    http_req_failed: ["rate<0.01"],
    "http_req_duration{scenario:browse}": ["p(95)<300"],
    "http_req_duration{scenario:cart}": ["p(95)<500"],
  },
};

export function setup() {
  const res = http.get(`${BASE}/api/v1/products?per_page=50`);
  const products = res.json("items");
  if (!products || products.length === 0) throw new Error("Seed the catalog first");
  const variants = [];
  for (const p of products) {
    const detail = http.get(`${BASE}/api/v1/products/${p.slug}`).json();
    for (const v of detail.variants) variants.push(v.id);
  }
  return { slugs: products.map((p) => p.slug), variants };
}

function pick(list) {
  return list[Math.floor(Math.random() * list.length)];
}

export function browse(data) {
  const list = http.get(`${BASE}/api/v1/products?sort=price_asc`);
  check(list, { "list 200": (r) => r.status === 200 });
  const search = http.get(`${BASE}/api/v1/products?q=shoe`);
  check(search, { "search 200": (r) => r.status === 200 });
  const detail = http.get(`${BASE}/api/v1/products/${pick(data.slugs)}`);
  check(detail, { "detail 200": (r) => r.status === 200 });
  sleep(PAUSE);
}

export function cart(data) {
  const add = http.post(
    `${BASE}/api/v1/cart/items`,
    JSON.stringify({ variant_id: pick(data.variants), quantity: 1 }),
    { headers: JSON_HEADERS },
  );
  check(add, { "add 200": (r) => r.status === 200 });
  const token = add.json("guest_token");
  const quote = http.post(
    `${BASE}/api/v1/cart/quote`,
    JSON.stringify({ country: "US", shipping_method: "standard" }),
    { headers: { ...JSON_HEADERS, "X-Cart-Token": token } },
  );
  check(quote, { "quote 200": (r) => r.status === 200 });
  sleep(PAUSE);
}
