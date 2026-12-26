"""Identity business logic: registration, login, email verification, password reset."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import cast

from flask import current_app
from sqlalchemy import CursorResult, delete, func, or_, select, update

from app.common.errors import BusinessRuleViolation, Conflict, Unauthorized, ValidationFailed
from app.common.time import utcnow
from app.extensions import db
from app.modules.audit import service as audit
from app.modules.identity.models import AccessToken, OneTimeToken, Permission, Role, User
from app.modules.identity.passwords import (
    hash_password,
    needs_rehash,
    policy_errors,
    verify_password,
)
from app.modules.identity.permissions import DEFAULT_ROLES, PERMISSIONS
from app.modules.identity.tokens import hash_token, new_token
from app.modules.notifications.service import queue_email

logger = logging.getLogger(__name__)


def normalize_email(email: str) -> str:
    return email.strip().lower()


def get_user_by_email(email: str) -> User | None:
    return db.session.execute(
        select(User).where(func.lower(User.email) == normalize_email(email))
    ).scalar_one_or_none()


def _check_password_policy(password: str, email: str) -> None:
    errors = policy_errors(password, email)
    if errors:
        raise ValidationFailed("Password does not meet the policy", details=errors)


def _issue_one_time_token(user: User, purpose: str, ttl_minutes: int) -> str:
    # Invalidate earlier unused tokens of the same purpose.
    db.session.execute(
        update(OneTimeToken)
        .where(
            OneTimeToken.user_id == user.id,
            OneTimeToken.purpose == purpose,
            OneTimeToken.used_at.is_(None),
        )
        .values(used_at=utcnow())
    )
    raw = new_token()
    db.session.add(
        OneTimeToken(
            user_id=user.id,
            purpose=purpose,
            token_hash=hash_token(raw),
            expires_at=utcnow() + timedelta(minutes=ttl_minutes),
        )
    )
    return raw


def _consume_one_time_token(raw: str, purpose: str) -> User:
    token = db.session.execute(
        select(OneTimeToken)
        .where(OneTimeToken.token_hash == hash_token(raw), OneTimeToken.purpose == purpose)
        .with_for_update()
    ).scalar_one_or_none()
    if token is None or token.used_at is not None or token.expires_at <= utcnow():
        raise BusinessRuleViolation("This link is invalid or has expired", code="invalid_token")
    token.used_at = utcnow()
    return db.session.get_one(User, token.user_id)


def _link(path: str, token: str) -> str:
    return f"{current_app.config['PUBLIC_BASE_URL']}{path}?token={token}"


def register(email: str, password: str, full_name: str) -> User:
    email = normalize_email(email)
    _check_password_policy(password, email)
    if get_user_by_email(email) is not None:
        raise Conflict("An account with this email already exists", code="email_taken")
    user = User(email=email, password_hash=hash_password(password), full_name=full_name.strip())
    db.session.add(user)
    db.session.flush()
    send_verification(user)
    audit.record("user.registered", "user", user.id, actor_id=user.id)
    db.session.commit()
    return user


def send_verification(user: User) -> None:
    raw = _issue_one_time_token(user, "verify_email", current_app.config["EMAIL_TOKEN_TTL_MINUTES"])
    queue_email(
        user.email,
        "verify_email",
        {
            "store": current_app.config["STORE_NAME"],
            "name": user.full_name or user.email,
            "link": _link("/verify-email", raw),
        },
        user_id=user.id,
    )


def resend_verification(email: str) -> None:
    user = get_user_by_email(email)
    if user is not None and user.is_active and not user.email_verified:
        send_verification(user)
        db.session.commit()


def verify_email(raw_token: str) -> User:
    user = _consume_one_time_token(raw_token, "verify_email")
    if user.email_verified_at is None:
        user.email_verified_at = utcnow()
    audit.record("user.email_verified", "user", user.id, actor_id=user.id)
    db.session.commit()
    return user


def login(email: str, password: str) -> tuple[str, AccessToken]:
    cfg = current_app.config
    user = get_user_by_email(email)
    now = utcnow()
    generic = Unauthorized("Email or password is incorrect", code="invalid_credentials")

    if user is None:
        verify_password(None, password)  # same cost as a real check
        raise generic
    if user.locked_until and user.locked_until > now:
        raise Unauthorized("Too many failed attempts. Try again later.", code="account_locked")
    if not verify_password(user.password_hash, password):
        user.failed_login_count += 1
        if user.failed_login_count >= cfg["MAX_FAILED_LOGINS"]:
            user.locked_until = now + timedelta(minutes=cfg["LOCKOUT_MINUTES"])
            user.failed_login_count = 0
            audit.record("user.locked", "user", user.id, actor_id=user.id)
        db.session.commit()
        raise generic
    if not user.is_active:
        raise Unauthorized("This account is disabled", code="account_disabled")

    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now
    raw, token = _create_access_token(user)
    audit.record("user.login", "user", user.id, actor_id=user.id)
    db.session.commit()
    return raw, token


def _create_access_token(user: User) -> tuple[str, AccessToken]:
    raw = new_token()
    token = AccessToken(
        user_id=user.id,
        token_hash=hash_token(raw),
        expires_at=utcnow() + timedelta(minutes=current_app.config["ACCESS_TOKEN_TTL_MINUTES"]),
    )
    db.session.add(token)
    return raw, token


def logout(token: AccessToken) -> None:
    token.revoked_at = utcnow()
    db.session.commit()


def revoke_all_tokens(user_id: int) -> None:
    db.session.execute(
        update(AccessToken)
        .where(AccessToken.user_id == user_id, AccessToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )


def request_password_reset(email: str) -> None:
    """Always succeeds from the caller's view, so it cannot reveal which emails exist."""
    user = get_user_by_email(email)
    if user is None or not user.is_active:
        return
    raw = _issue_one_time_token(
        user, "reset_password", current_app.config["RESET_TOKEN_TTL_MINUTES"]
    )
    queue_email(
        user.email,
        "password_reset",
        {
            "store": current_app.config["STORE_NAME"],
            "name": user.full_name or user.email,
            "link": _link("/reset-password", raw),
        },
        user_id=user.id,
    )
    audit.record("user.password_reset_requested", "user", user.id, actor_id=user.id)
    db.session.commit()


def reset_password(raw_token: str, new_password: str) -> None:
    user = _consume_one_time_token(raw_token, "reset_password")
    _check_password_policy(new_password, user.email)
    _set_password(user, new_password)
    audit.record("user.password_reset", "user", user.id, actor_id=user.id)
    db.session.commit()


def change_password(user: User, current_password: str, new_password: str) -> None:
    if not verify_password(user.password_hash, current_password):
        raise Unauthorized("Current password is incorrect", code="invalid_credentials")
    _check_password_policy(new_password, user.email)
    _set_password(user, new_password)
    audit.record("user.password_changed", "user", user.id, actor_id=user.id)
    db.session.commit()


def _set_password(user: User, new_password: str) -> None:
    user.password_hash = hash_password(new_password)
    user.failed_login_count = 0
    user.locked_until = None
    revoke_all_tokens(user.id)
    queue_email(
        user.email,
        "password_changed",
        {"store": current_app.config["STORE_NAME"], "name": user.full_name or user.email},
        user_id=user.id,
    )


def purge_expired_tokens() -> int:
    now = utcnow()
    cutoff = now - timedelta(days=7)
    a = cast(
        CursorResult,
        db.session.execute(
            delete(AccessToken).where(
                or_(AccessToken.expires_at < cutoff, AccessToken.revoked_at < cutoff)
            )
        ),
    )
    b = cast(
        CursorResult,
        db.session.execute(delete(OneTimeToken).where(OneTimeToken.expires_at < cutoff)),
    )
    db.session.commit()
    return int(a.rowcount or 0) + int(b.rowcount or 0)


# --- roles -----------------------------------------------------------------


def seed_roles() -> None:
    existing = {p.name: p for p in db.session.execute(select(Permission)).scalars()}
    for name, description in PERMISSIONS.items():
        if name not in existing:
            existing[name] = Permission(name=name, description=description)
            db.session.add(existing[name])
    for role_name, perm_names in DEFAULT_ROLES.items():
        role = db.session.execute(select(Role).where(Role.name == role_name)).scalar_one_or_none()
        if role is None:
            role = Role(name=role_name)
            db.session.add(role)
        role.permissions = [existing[p] for p in perm_names]
    db.session.commit()


def get_role(name: str) -> Role:
    role = db.session.execute(select(Role).where(Role.name == name)).scalar_one_or_none()
    if role is None:
        raise ValidationFailed(f"Unknown role {name!r}", code="unknown_role")
    return role


def set_user_roles(user: User, role_names: list[str], actor: User) -> User:
    if (
        user.id == actor.id
        and "admin" not in role_names
        and "admin" in {r.name for r in user.roles}
    ):
        raise BusinessRuleViolation("You cannot remove your own admin role", code="self_demotion")
    before = sorted(r.name for r in user.roles)
    user.roles = [get_role(n) for n in role_names]
    user.is_staff = bool(user.roles)
    revoke_all_tokens(user.id)  # force a fresh login with the new permissions
    audit.record(
        "user.roles_changed", "user", user.id, {"before": before, "after": sorted(role_names)}
    )
    db.session.commit()
    return user


def create_staff_user(email: str, password: str, full_name: str, role_names: list[str]) -> User:
    email = normalize_email(email)
    _check_password_policy(password, email)
    user = get_user_by_email(email)
    if user is None:
        user = User(email=email, password_hash=hash_password(password), full_name=full_name)
        db.session.add(user)
    user.email_verified_at = user.email_verified_at or utcnow()
    user.roles = [get_role(n) for n in role_names]
    user.is_staff = True
    db.session.flush()
    audit.record("user.staff_created", "user", user.id, {"roles": role_names})
    db.session.commit()
    return user
