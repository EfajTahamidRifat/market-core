"""Cookie sessions for the HTML pages.

Signing in creates the same hashed access token the API uses and keeps the raw token
in the signed, HttpOnly session cookie. Signing out, password changes, role changes
and disabling an account revoke it, exactly as for API tokens.
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from urllib.parse import urlparse

from flask import abort, g, redirect, request, session, url_for
from sqlalchemy import select

from app.common.time import utcnow
from app.extensions import db
from app.modules.identity.models import AccessToken, User
from app.modules.identity.tokens import hash_token

SESSION_KEY = "auth"


def start(raw_token: str) -> None:
    session.clear()
    session[SESSION_KEY] = raw_token
    session.permanent = True


def end() -> None:
    raw = session.get(SESSION_KEY)
    if raw:
        token = db.session.execute(
            select(AccessToken).where(AccessToken.token_hash == hash_token(raw))
        ).scalar_one_or_none()
        if token is not None and token.revoked_at is None:
            token.revoked_at = utcnow()
            db.session.commit()
    session.clear()


def load_user() -> None:
    """before_request hook: put the signed-in user (or None) on g."""
    g.current_user = None
    g.current_token = None
    raw = session.get(SESSION_KEY)
    if not raw:
        return
    token = db.session.execute(
        select(AccessToken).where(AccessToken.token_hash == hash_token(raw))
    ).scalar_one_or_none()
    if (
        token is None
        or token.revoked_at is not None
        or token.expires_at <= utcnow()
        or not token.user.is_active
    ):
        session.pop(SESSION_KEY, None)
        return
    g.current_user = token.user
    g.current_token = token


def user() -> User | None:
    return g.get("current_user")


def required_user() -> User:
    """The signed-in user, for views already behind login_required."""
    current = g.get("current_user")
    if current is None:
        abort(401)
    return current


def safe_next(target: str | None, default: str) -> str:
    """Only allow redirects to paths on this site (no open redirects)."""
    if not target:
        return default
    parsed = urlparse(target)
    if parsed.scheme or parsed.netloc or not target.startswith("/") or target.startswith("//"):
        return default
    return target


def login_required(view: Callable) -> Callable:
    @functools.wraps(view)
    def wrapper(*args, **kwargs):
        if user() is None:
            return redirect(url_for("account.login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)

    return wrapper


def staff_required(permission: str | None = None) -> Callable:
    def decorator(view: Callable) -> Callable:
        @functools.wraps(view)
        def wrapper(*args, **kwargs):
            current = user()
            if current is None:
                return redirect(url_for("account.login", next=request.full_path.rstrip("?")))
            if not current.is_staff:
                abort(403)
            if permission is not None:
                if "permissions" not in g:
                    g.permissions = current.permission_names()
                if permission not in g.permissions:
                    abort(403)
            return view(*args, **kwargs)

        return wrapper

    return decorator


def can(permission: str) -> bool:
    current = user()
    if current is None:
        return False
    if "permissions" not in g:
        g.permissions = current.permission_names()
    return permission in g.permissions
