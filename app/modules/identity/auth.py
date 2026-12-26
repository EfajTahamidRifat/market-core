"""Bearer-token authentication and permission checks.

Tokens are sent as `Authorization: Bearer <token>`. Browsers never attach this header
automatically, which is why the JSON API does not need CSRF tokens.
"""

from __future__ import annotations

from flask import g, request
from sqlalchemy import select

from app.common.errors import Forbidden, Unauthorized
from app.common.time import utcnow
from app.extensions import db
from app.modules.identity.models import AccessToken, User
from app.modules.identity.tokens import hash_token


def _bearer_token() -> str | None:
    header = request.headers.get("Authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        return None
    return value.strip()


def load_current_user() -> User | None:
    if "current_user" in g:
        return g.current_user
    g.current_user = None
    g.current_token = None
    raw = _bearer_token()
    if raw is None:
        return None
    token = db.session.execute(
        select(AccessToken).where(AccessToken.token_hash == hash_token(raw))
    ).scalar_one_or_none()
    if token is None or token.revoked_at is not None or token.expires_at <= utcnow():
        raise Unauthorized("Your session has expired. Sign in again.", code="invalid_token")
    if not token.user.is_active:
        raise Unauthorized("This account is disabled", code="account_disabled")
    g.current_user = token.user
    g.current_token = token
    return token.user


def current_user() -> User:
    user = load_current_user()
    if user is None:
        raise Unauthorized("Sign in to continue", code="authentication_required")
    return user


def enforce_auth(requirement: str) -> User:
    user = current_user()
    if requirement == "user":
        return user
    if "permissions" not in g:
        g.permissions = user.permission_names()
    if requirement not in g.permissions:
        raise Forbidden("You do not have permission to do this", code="permission_denied")
    return user
