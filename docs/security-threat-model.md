# Security threat model

Assets: customer accounts and personal data, order and payment records, stock levels,
staff permissions, Stripe and SMTP credentials. Card data is never received (Stripe.js
sends it straight to Stripe).

Trust boundaries: the internet ↔ Nginx; Nginx ↔ app; app ↔ PostgreSQL/Redis (private
network); app ↔ Stripe (outbound HTTPS, inbound signed webhooks); app ↔ SMTP.

| Threat | Mitigation in this codebase | Test or evidence |
|---|---|---|
| SQL injection | SQLAlchemy parameters only; no string-built SQL with user input | `test_search_input_is_parameterized` |
| XSS | Jinja2 autoescaping on every template; page data passed with `tojson` in JSON script blocks; HTML pages send a CSP with no `unsafe-inline` for scripts or styles; JSON responses send `default-src 'none'` | `test_security_headers`, `test_html_responses_carry_strict_csp` |
| CSRF | API: bearer tokens in a header, which browsers do not send automatically (ADR 0006). Web pages: per-session CSRF token on every POST form, `SameSite=Lax` cookies | `test_post_without_csrf_token_is_rejected` |
| Broken access control, privilege escalation | Permission required per endpoint in the `endpoint` decorator; role changes need `users:manage`; admins cannot remove their own admin role; role change revokes tokens | `test_every_permission_route_refuses_customers_and_anonymous`, `test_support_role_cannot_escalate` |
| IDOR | Customer queries always filter by the signed-in user; orders are looked up by number and owner | `test_customer_cannot_see_another_customers_order`, `test_address_book_is_private` |
| Credential stuffing, brute force | Argon2id; lockout after 5 failures for 15 minutes; login rate limit; same error for unknown email and wrong password | `test_account_locks_after_repeated_failures` |
| Session hijacking | Web sessions are signed `HttpOnly` cookies (`Secure` in production) holding an access token; random 256-bit tokens, stored hashed, 12 hour expiry, revoked on logout, password change, role change and account disable; HSTS in production | identity tests |
| Password reset abuse | Single-use hashed tokens, 30 minute expiry, new request invalidates old token, no account enumeration, all sessions revoked after reset | identity tests |
| Rate-limit bypass | Limits keyed on client IP; `ProxyFix` trusts only `TRUST_PROXY_HOPS` proxies so `X-Forwarded-For` cannot be spoofed past Nginx; Redis storage required in production | config tests |
| Webhook forgery and replay | HMAC signature check, 5 minute window, unique event ids, amount and currency must match | checkout and Stripe adapter tests |
| Price tampering | Server computes every amount; extra client fields are ignored; optional `expected_total` only stops checkout | `test_modified_browser_price_is_ignored` |
| Overselling, double spending coupons | Conditional updates and row locks | concurrency tests |
| Double charge or double refund | Idempotency keys on checkout, PaymentIntents and refunds; duplicate payments refunded | checkout tests |
| File upload attacks | Size cap, decoder allow-list (JPEG, PNG, WebP), pixel cap, re-encode, random file names, served by Nginx with `nosniff` and no script execution | upload tests |
| Sensitive data exposure | No password hashes or tokens in responses; audit log redacts secret-looking keys; Sentry is off unless `SENTRY_DSN` is set; review authors shown by first name only | tests and code review |
| Secrets in the repo | Settings from environment only; `.env` ignored; production refuses missing or weak secrets | config tests |
| Dependency vulnerabilities | Pinned versions; `pip-audit` and `bandit` in CI | CI |
| Email template injection | `str.format_map` on fixed templates with string values only | `test_template_injection_is_not_evaluated` |
| Open redirect | Sign-in `next` targets limited to local paths | `test_login_ignores_offsite_next` |
| Clickjacking | `frame-ancestors 'none'` and `X-Frame-Options: DENY` | `test_html_responses_carry_strict_csp` |
| Fake payments from the browser | The test payment route exists only with the fake provider outside production and staging, and goes through the signed webhook handler | `test_simulated_payment_is_off_in_production` |
| Header injection via request id | Incoming `X-Request-ID` accepted only if it matches `[A-Za-z0-9-]{8,64}` | `test_request_id_is_sanitised` |

Remaining risks are listed in `security-review.md` and `known-limitations.md`.
