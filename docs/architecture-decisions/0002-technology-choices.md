# ADR 0002: Technology choices

Status: accepted

| Need | Choice | Why |
|---|---|---|
| Web framework | Flask 3 | Small, explicit, required by the project brief |
| ORM and migrations | SQLAlchemy 2, Alembic via Flask-Migrate | Typed models, explicit transactions, reviewed migrations |
| Database | PostgreSQL 16 | Row locks, partial indexes, check constraints, JSONB, full-text search |
| Validation | Pydantic 2 | Request and response schemas that also generate OpenAPI |
| Password hashing | argon2-cffi (Argon2id) | Current OWASP recommendation |
| Rate limiting | Flask-Limiter with Redis | Shared counters across workers |
| Background jobs | Celery 5 with Redis broker | Retries, scheduling, mature |
| Payments | Stripe PaymentIntents (stripe-python 17) | Card data never touches the server; signed webhooks |
| Images | Pillow | Decode and re-encode uploads to prove they are images |
| Metrics, errors | prometheus_client, sentry-sdk | Standard formats |
| Server | Gunicorn behind Nginx | Standard Python deployment |
| Tests | pytest, pytest-cov, k6 | Real PostgreSQL in tests; k6 for load |

Not used: a frontend framework (the UI will be server-rendered Jinja2 when it is built),
JWT (see ADR 0006), a search engine (PostgreSQL full-text is enough for one store's catalog).

All runtime versions are pinned in `requirements.txt`.
