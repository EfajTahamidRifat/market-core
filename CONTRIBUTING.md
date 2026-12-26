# Contributing

Thanks for helping. Please open an issue before large changes so we can agree on the approach.

## Setup
Follow "Local development" in the README.

## Rules
- Keep business logic in `service.py`; keep `api.py` thin.
- Money is integer minor units. Never use floats for amounts.
- Every endpoint uses the `endpoint` decorator with request and response models and an
  `auth` value. Run `flask export-openapi` after changing the API.
- Model changes need a migration (`flask db migrate`), reviewed by hand.
- New behaviour needs tests. Bug fixes need a test that failed before the fix.
- Do not weaken validation, security checks or tests to make CI pass.
- Never commit secrets or real customer data.

## Before opening a pull request
```bash
ruff check . && ruff format --check . && mypy app && bandit -q -r app && pytest
```

## Commit messages
Short imperative summary line ("Add coupon usage limit check"), then details if needed.
