// k6 stress test: a realistic shop mix that ramps up until the server slows down.
//   python -m loadtest.prepare --users 300 --out loadtest-users.json
//   k6 run -e BASE_URL=http://localhost:8000 -e USERS=loadtest-users.json \
//          -e PEAK=300 loadtest/storefront_mix.js
// The mix per arriving visitor: 70% browse pages, 20% add to bag and view it,
// 10% signed-in checkout (creates an order and a payment). Needs RATELIMIT_ENABLED=false
// on a non-production instance, because all traffic comes from one IP.
import http from "k6/http";
import { check } from "k6";
import { SharedArray } from "k6/data";
import exec from "k6/execution";

const BASE = __ENV.BASE_URL || "http://localhost:8000";
const PEAK = Number(__ENV.PEAK || 300); // visitors arriving per second at the top
const HOLD = __ENV.HOLD || "1m";
const shoppers = new SharedArray("shoppers", () => JSON.parse(open(__ENV.USERS)));

export const options = {
  discardResponseBodies: false,
  scenarios: {
    visitors: {
      executor: "ramping-arrival-rate",
      startRate: 10,
      timeUnit: "1s",
      preAllocatedVUs: 200,
      maxVUs: 2000,
      stages: [
        { target: Math.round(PEAK / 4), duration: "1m" },
        { target: Math.round(PEAK / 2), duration: "1m" },
        { target: PEAK, duration: "1m" },
        { target: PEAK, duration: HOLD },
      ],
    },
  },
  thresholds: {
    http_req_failed: ["rate<0.01"],
    "http_req_duration{kind:page}": ["p(95)<800"],
    "http_req_duration{kind:checkout}": ["p(95)<1500"],
  },
};

export function setup() {
  const list = http.get(`${BASE}/api/v1/products?per_page=50`).json("items");
  if (!list || !list.length) throw new Error("Seed the catalog first");
  const variants = [];
  for (const p of list) {
    for (const v of http.get(`${BASE}/api/v1/products/${p.slug}`).json("variants")) {
      variants.push(v.id);
    }
  }
  const categories = ["outerwear", "knitwear", "tops", "trousers"];
  return { slugs: list.map((p) => p.slug), variants, categories };
}

const pick = (xs) => xs[Math.floor(Math.random() * xs.length)];
const page = (url) => http.get(url, { tags: { kind: "page" } });

function browse(d) {
  check(page(`${BASE}/`), { "home 200": (r) => r.status === 200 });
  check(page(`${BASE}/shop/${pick(d.categories)}?sort=price_asc`), { "list 200": (r) => r.status === 200 });
  check(page(`${BASE}/shop?q=${pick(["wool", "linen", "shirt", "coat"])}`), { "search 200": (r) => r.status === 200 });
  check(page(`${BASE}/products/${pick(d.slugs)}`), { "product 200": (r) => r.status === 200 });
}

function bag(d) {
  const jar = http.cookieJar();
  const product = page(`${BASE}/products/${pick(d.slugs)}`);
  const token = (product.body.match(/name="csrf_token" value="([^"]+)"/) || [])[1];
  const add = http.post(
    `${BASE}/bag/add`,
    { csrf_token: token, variant_id: String(pick(d.variants)), quantity: "1" },
    { tags: { kind: "page" }, jar },
  );
  check(add, { "bag add ok": (r) => r.status === 200 });
}

function buy(d) {
  const shopper = shoppers[exec.scenario.iterationInTest % shoppers.length];
  const headers = { Authorization: `Bearer ${shopper.token}`, "Content-Type": "application/json" };
  const tags = { kind: "checkout" };
  const add = http.post(`${BASE}/api/v1/cart/items`,
    JSON.stringify({ variant_id: pick(d.variants), quantity: 1 }), { headers, tags });
  check(add, { "cart add 200": (r) => r.status === 200 });
  const order = http.post(`${BASE}/api/v1/checkout`,
    JSON.stringify({ address_id: shopper.address_id, shipping_method: "standard" }),
    { headers: { ...headers, "Idempotency-Key": `${exec.scenario.iterationInTest}-${Date.now()}` }, tags });
  check(order, { "checkout 201": (r) => r.status === 201 || r.status === 200 });
}

export default function (d) {
  const roll = Math.random();
  if (roll < 0.7) browse(d);
  else if (roll < 0.9) bag(d);
  else buy(d);
}
