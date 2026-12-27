# Deployment guide

Target: one Linux VPS (Ubuntu 24.04 or similar, 2 vCPU and 4 GB RAM or more) with
Docker Engine and the Compose plugin. Status: these steps have been written from the
compose file; they have not yet been run on a real server.

## 1. Prepare
```bash
sudo apt update && sudo apt install -y docker.io docker-compose-v2 git
git clone https://github.com/EfajTahamidRifat/market-core.git && cd market-core
cp .env.example .env
```
Edit `.env`:
- `APP_ENV=production`
- `SECRET_KEY`: at least 32 random characters (`python3 -c "import secrets;print(secrets.token_urlsafe(48))"`)
- `POSTGRES_PASSWORD`: a strong password (used by compose)
- `PUBLIC_BASE_URL=https://your-domain`
- `PAYMENT_PROVIDER=stripe`, `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`
- `MAIL_BACKEND=smtp` and the `SMTP_*` values
- `RATELIMIT_STORAGE_URI=redis://redis:6379/1` (compose sets this)

The app refuses to start in production if the secret key is weak, Stripe keys are
missing, the base URL is not HTTPS, or rate limits use memory storage.

## 2. Start
```bash
docker compose up -d --build
docker compose run --rm web flask create-admin --email you@example.com
curl -s http://localhost:8000/readyz
```
`migrate` runs `flask db upgrade` before `web`, `worker` and `beat` start.

## 3. HTTPS
Put TLS in front of the compose Nginx, for example host Nginx or Caddy with
Let's Encrypt, proxying to `127.0.0.1:8000`, or add a `listen 443 ssl` server to
`deploy/nginx/nginx.conf` with certificates from certbot. Keep `TRUST_PROXY_HOPS`
equal to the number of proxies in front of gunicorn (compose sets 1; set 2 if you add
another proxy). Close every port except 80 and 443 in the firewall.

Notes on the bundled `deploy/nginx/nginx.conf`:
- It looks up the `web` container through Docker's DNS on each request, so recreating
  `web` (for example `docker compose up -d --build`) does not need an nginx restart.
- It passes the browser's full `Host` header, port included, so redirects work when
  the site runs on a port such as `localhost:8000`. A host proxy in front of it must
  pass the original `Host` header too.

## 4. Stripe
In the Stripe dashboard add the endpoint `https://your-domain/api/v1/payments/webhook`
with the events listed in `api-specification.md`, and copy its signing secret into
`STRIPE_WEBHOOK_SECRET`. Use test-mode keys on staging.

## 5. Staging
Use the same steps on a second server or a second compose project
(`docker compose -p market-staging ...`) with test-mode Stripe keys and
`APP_ENV=staging` (same safety checks as production).

## Upgrading
```bash
git pull
docker compose build
docker compose run --rm migrate        # apply new migrations
docker compose up -d
```
Take a database backup first (`backup-and-recovery.md`).

## Rollback
1. `git checkout <previous tag>` and `docker compose build`.
2. If the release added migrations, downgrade first with the new code:
   `docker compose run --rm web flask db downgrade <previous revision>`.
   If a migration cannot be reversed safely, restore the backup instead.
3. `docker compose up -d` and check `/readyz`.

## Monitoring
- Liveness `GET /healthz`, readiness `GET /readyz` (database and Redis).
- Prometheus metrics at `/metrics` (blocked by Nginx except from localhost).
- JSON logs on stdout: `docker compose logs -f web worker`.
- Errors: set `SENTRY_DSN`.
- Worker health: the compose healthcheck pings the Celery worker.
