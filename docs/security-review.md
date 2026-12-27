# Security review

Date: 2026-12-27. This is a self-review by the project author with automated tools.
It is not an independent audit.

## Automated checks (all run in CI on every push)
| Tool | Scope | Result at this date |
|---|---|---|
| ruff (incl. flake8-bandit rules) | `app`, `tests` | No findings |
| bandit 1.9.4 | `app` | No findings (asserts replaced with explicit checks) |
| mypy 2.5 | `app` | No findings |
| pip-audit 2.10.1 | `requirements.txt` | 1 known issue, see below |
| pytest | 168 tests incl. access-control matrix, adversarial cases and web security checks | All pass |
| Playwright | 5 browser journeys; fail on any CSP violation in the console | Run in CI |

## Known dependency issue
**Pillow 13.0.0, CVE-2026-137940**: an integer overflow in `ImageMath` divide and modulo
on mode `I` images (reachable from crafted TIFF files) can crash the process.
No fixed Pillow release exists at the time of writing.

Why the risk is low here:
- The code never calls `ImageMath`.
- Uploads are opened with `formats=["JPEG", "PNG", "WEBP"]`, so TIFF files are never
  parsed (`test_image_upload_never_parses_tiff`).
- Only staff with `catalog:write` can upload.

CI ignores this one id explicitly in `.github/workflows/ci.yml`. Remove the ignore and
upgrade as soon as Pillow publishes a fix.

## Manual review notes
- Every admin route declares a permission; a test calls each one as a customer and as
  an anonymous user.
- All payment state changes happen in `payments/service.py` and require a verified
  provider status.
- Provider network calls are made outside database locks, except when cancelling an
  unpaid order (customer cancel, staff cancel, expiry job), where the order row stays
  locked during one retrieve and one cancel call (15 second timeout each). This keeps a
  late payment and a cancellation from racing.

## Not done yet
- OWASP ZAP: a manual workflow exists (`.github/workflows/zap-baseline.yml`) but has not
  been run yet.
- No penetration test or third-party audit.
- The HTML UI had a self-review only (sessions, CSRF, CSP, escaping, redirects); see `web-ui.md`.
