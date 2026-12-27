# Test results

Recorded 2026-12-27 on the development container (Python 3.13, PostgreSQL 16,
Redis 7). CI runs the same suite on Python 3.12, plus the browser tests against a live server
(run 52037937223 on commit 11b0d20: all jobs passed).

| Check | Result |
|---|---|
| pytest | 168 passed, 0 failed |
| Line coverage (`pytest --cov`) | 83% of `app/` (web views lower than services) |
| Playwright browser tests (CI, Chromium) | 5 passed, no CSP violations |
| ruff check, ruff format --check | clean |
| mypy app | clean |
| bandit -r app | clean |
| pip-audit | 1 known issue without a fix (Pillow, see security-review.md) |
| `flask db upgrade`, `flask db check`, `flask db downgrade base` | clean |

Lowest coverage: admin web views' error branches, `app/seed.py` (demo data), the mail
SMTP backend. Browser tests cover the web views end to end but are not counted in
coverage. Coverage is a guide, not a target.

What these results mean: the code is **implemented and tested**. It has not been
verified in staging, deployed to production or independently audited.
