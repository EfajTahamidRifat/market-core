# Test results

Recorded 2026-12-26 on the development container (Python 3.13, PostgreSQL 16,
Redis 7). CI runs the same suite on Python 3.12.

| Check | Result |
|---|---|
| pytest | 151 passed, 0 failed |
| Line coverage (`pytest --cov`) | 90% of `app/` |
| ruff check, ruff format --check | clean |
| mypy app | clean |
| bandit -r app | clean |
| pip-audit | 1 known issue without a fix (Pillow, see security-review.md) |
| `flask db upgrade`, `flask db check`, `flask db downgrade base` | clean |

Lowest coverage: `app/seed.py` (demo data, not tested), mail SMTP backend, and some
admin error branches. Coverage is a guide, not a target.

What these results mean: the code is **implemented and tested**. It has not been
verified in staging, deployed to production or independently audited.
