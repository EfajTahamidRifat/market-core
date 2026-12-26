# Incident response

## First steps for any incident
1. Note the time and what users see.
2. `curl /readyz` and `docker compose ps`.
3. `docker compose logs --since 30m web worker | grep '"level": "ERROR"'`.
   Each request log has a `request_id`; responses carry the same id in `X-Request-ID`.
4. Check Sentry if configured.

## Playbooks
**Database down**: `/readyz` shows `database: error`. Restart `db`, check disk space
(`df -h`), then restart `web`, `worker`, `beat`.

**Payments stuck in payment_pending**: check webhook deliveries in the Stripe dashboard.
Run `docker compose run --rm web flask reconcile-payments` to query Stripe directly.
Fix the webhook secret if signatures fail (logs show `webhook_signature_rejected`).

**Payment held as review**: an amount mismatch. Compare the order and the Stripe
PaymentIntent, then refund or fulfil by hand. The audit log has `payment.amount_mismatch`.

**Emails not sending**: rows stay `pending` in `notifications` and `last_error` says why.
Fix SMTP settings; the retry job re-queues pending rows every 2 minutes. Rows marked
`failed` after 5 attempts need a manual retry.

**Stock looks wrong**: `GET /api/v1/admin/inventory/{variant_id}/movements` shows every
change. The sum of movements equals `on_hand` and `reserved`.

**Suspected account takeover**: disable the account
(`POST /api/v1/admin/customers/{id}/disable`, which revokes all tokens) and review
`audit_logs` for that user.

**Leaked secret**: rotate it (Stripe dashboard, SMTP, `SECRET_KEY`), update `.env`,
restart. Rotating `SECRET_KEY` does not sign anyone out because tokens are stored hashed
in the database; to sign everyone out, revoke all rows in `access_tokens`.

## After the incident
Write down the timeline, cause, fix and follow-up tasks in the repository's issues.
