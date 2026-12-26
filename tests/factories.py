"""Helpers that build test data directly through the ORM and services."""

from __future__ import annotations

from datetime import timedelta

from app.common.time import utcnow
from app.extensions import db
from app.modules.identity.models import AccessToken, User
from app.modules.identity.passwords import hash_password
from app.modules.identity.service import get_role, seed_roles
from app.modules.identity.tokens import hash_token, new_token

DEFAULT_PASSWORD = "correct horse battery"


class Factory:
    def __init__(self) -> None:
        self._seq = 0
        self._roles_seeded = False

    def seq(self) -> int:
        self._seq += 1
        return self._seq

    def user(self, *, email: str | None = None, verified: bool = True, roles=(), **kw) -> User:
        if roles and not self._roles_seeded:
            seed_roles()
            self._roles_seeded = True
        user = User(
            email=email or f"user{self.seq()}@example.com",
            password_hash=hash_password(kw.pop("password", DEFAULT_PASSWORD)),
            full_name=kw.pop("full_name", "Test User"),
            email_verified_at=utcnow() if verified else None,
            **kw,
        )
        user.roles = [get_role(r) for r in roles]
        user.is_staff = bool(roles)
        db.session.add(user)
        db.session.commit()
        return user

    def token(self, user: User) -> str:
        raw = new_token()
        db.session.add(
            AccessToken(
                user_id=user.id,
                token_hash=hash_token(raw),
                expires_at=utcnow() + timedelta(hours=1),
            )
        )
        db.session.commit()
        return raw

    def headers(self, user: User) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token(user)}"}
