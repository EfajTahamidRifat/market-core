"""CSRF protection for the HTML pages.

Each browser session gets a random token. Every POST form carries it in a hidden field
(or the `X-CSRF-Token` header for fetch calls) and it is compared in constant time.
The JSON API under /api/v1 does not use cookies, so it does not need this.
"""

from __future__ import annotations

import hmac
import secrets

from flask import abort, request, session

FIELD = "csrf_token"
HEADER = "X-CSRF-Token"


def get_token() -> str:
    token = session.get(FIELD)
    if not token:
        token = secrets.token_urlsafe(32)
        session[FIELD] = token
    return token


def protect() -> None:
    """before_request hook for web blueprints."""
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    expected = session.get(FIELD)
    sent = request.form.get(FIELD) or request.headers.get(HEADER) or ""
    if not expected or not hmac.compare_digest(expected, sent):
        abort(400, description="Your session expired. Reload the page and try again.")
