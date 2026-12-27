# Storefront and admin UI

The web UI is rendered on the server with Jinja2. It uses plain HTML, CSS and small
vanilla JavaScript files. There is no front-end build step and no framework.

## Pages
| Area | Routes | Module |
|---|---|---|
| Storefront | `/`, `/shop`, `/shop/<category>`, `/search`, `/products/<slug>` | `app/web/shop.py` |
| Bag and checkout | `/bag`, `/checkout`, `/checkout/pay/<number>`, `/checkout/complete/<number>` | `app/web/storefront_checkout.py` |
| Account | `/login`, `/register`, `/forgot-password`, `/reset-password`, `/verify-email`, `/account/...` | `app/web/account.py` |
| Admin | `/admin/...` | `app/web/admin.py` |

Views call the same service layer as the JSON API, so business rules (prices, stock,
order states, refunds) live in one place. Admin views check the same permissions as the
matching API routes.

## Design
- Warm paper and ink palette, Cormorant Garamond for display type and Inter for text.
  Both fonts are self-hosted (SIL Open Font License, see `app/static/THIRD_PARTY.md`).
- Motion: Lenis smooth scrolling (MIT, vendored) on devices with a mouse, line-by-line
  heading reveals, clip reveals on images, a slow marquee, header hide on scroll and
  page cross-fades through the View Transitions API where the browser supports it.
- `prefers-reduced-motion: reduce` turns smooth scrolling, reveals and transitions off.
- Everything works without JavaScript: the size and colour swatches replace a normal
  `<select>`, and quantity changes fall back to a submit button.
- The admin console uses a separate, denser layout with no smooth scrolling.

## Speed
Pages for signed-out visitors are cached in Redis for `PAGE_CACHE_SECONDS` (default 30)
and filled in with each visitor's own CSRF token and bag count. The category menu is
cached for `CATALOG_CACHE_SECONDS` (default 60). So catalog edits, prices and the
"in stock" note on product pages can take up to that long to show for signed-out
visitors. Stock is always checked again when a shopper adds to the bag and at checkout.
See `performance-report.md`.

## Security
- Cookie sessions are signed, `HttpOnly`, `SameSite=Lax`, and `Secure` in production.
  The session stores an access token that is checked and can be revoked like an API token.
- Every state-changing form carries a CSRF token, checked on all web blueprints.
- HTML pages send a strict content security policy: scripts only from this site and
  `js.stripe.com`, no inline scripts, no inline styles, no framing. Page data goes in
  `<script type="application/json">` blocks.
- Redirect targets after sign-in are limited to paths on this site.
- Card details are collected by Stripe's Payment Element and never reach this server.
  Orders are marked paid only from Stripe's signed webhook.
- The test payment button exists only with the fake provider outside production and
  staging, and it goes through the signed webhook handler.

## Demo images
`flask seed-demo` draws simple garment pictures with Pillow (`app/seed_art.py`), so the
demo works offline and has no image licence questions. Replace them with real product
photos in the admin.
