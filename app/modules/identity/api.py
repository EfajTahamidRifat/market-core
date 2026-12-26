"""Identity endpoints."""

from __future__ import annotations

from flask import Blueprint, g
from sqlalchemy import select

from app.common.api import USER, endpoint
from app.common.errors import NotFound
from app.extensions import db, limiter
from app.modules.identity import service
from app.modules.identity.auth import current_user
from app.modules.identity.models import Role, User
from app.modules.identity.schemas import (
    ChangePasswordIn,
    EmailIn,
    LoginIn,
    MessageOut,
    RegisterIn,
    ResetPasswordIn,
    RoleOut,
    SetRolesIn,
    TokenIn,
    TokenOut,
    UserOut,
)

bp = Blueprint("identity", __name__, url_prefix="/api/v1")
TAGS = ["Identity"]


@bp.post("/auth/register")
@limiter.limit("10 per hour")
@endpoint("Create a customer account", tags=TAGS, body=RegisterIn, response=UserOut, status=201)
def register(body: RegisterIn):
    user = service.register(body.email, body.password, body.full_name)
    return UserOut.from_user(user)


@bp.post("/auth/verify-email")
@limiter.limit("20 per hour")
@endpoint("Confirm an email address", tags=TAGS, body=TokenIn, response=MessageOut)
def verify_email(body: TokenIn):
    service.verify_email(body.token)
    return MessageOut(message="Email confirmed")


@bp.post("/auth/resend-verification")
@limiter.limit("5 per hour")
@endpoint(
    "Send the confirmation email again", tags=TAGS, body=EmailIn, response=MessageOut, status=202
)
def resend_verification(body: EmailIn):
    service.resend_verification(body.email)
    return MessageOut(message="If the account needs confirmation, an email is on its way")


@bp.post("/auth/login")
@limiter.limit("10 per minute")
@endpoint("Sign in and get an access token", tags=TAGS, body=LoginIn, response=TokenOut)
def login(body: LoginIn):
    raw, token = service.login(body.email, body.password)
    return TokenOut(
        access_token=raw, expires_at=token.expires_at, user=UserOut.from_user(token.user)
    )


@bp.post("/auth/logout")
@endpoint("Revoke the current access token", tags=TAGS, auth=USER, status=204)
def logout():
    service.logout(g.current_token)


@bp.post("/auth/password/forgot")
@limiter.limit("5 per hour")
@endpoint("Email a password reset link", tags=TAGS, body=EmailIn, response=MessageOut, status=202)
def forgot_password(body: EmailIn):
    service.request_password_reset(body.email)
    return MessageOut(message="If an account exists for this email, a reset link is on its way")


@bp.post("/auth/password/reset")
@limiter.limit("10 per hour")
@endpoint(
    "Set a new password with a reset token", tags=TAGS, body=ResetPasswordIn, response=MessageOut
)
def reset_password(body: ResetPasswordIn):
    service.reset_password(body.token, body.new_password)
    return MessageOut(message="Password updated. Sign in with your new password.")


@bp.post("/auth/password/change")
@limiter.limit("10 per hour")
@endpoint(
    "Change the password of the signed-in user",
    tags=TAGS,
    body=ChangePasswordIn,
    response=MessageOut,
    auth=USER,
)
def change_password(body: ChangePasswordIn):
    service.change_password(current_user(), body.current_password, body.new_password)
    return MessageOut(message="Password changed. Sign in again on your other devices.")


@bp.get("/me")
@endpoint("Get the signed-in user", tags=TAGS, response=UserOut, auth=USER)
def me():
    return UserOut.from_user(current_user())


@bp.get("/admin/roles")
@endpoint("List staff roles", tags=["Admin: Staff"], response=list[RoleOut], auth="users:manage")
def list_roles():
    roles = db.session.execute(select(Role).order_by(Role.name)).scalars()
    return [
        RoleOut(
            name=r.name,
            description=r.description,
            permissions=sorted(p.name for p in r.permissions),
        ).model_dump()
        for r in roles
    ]


@bp.put("/admin/users/<int:user_id>/roles")
@endpoint(
    "Set a user's staff roles",
    tags=["Admin: Staff"],
    body=SetRolesIn,
    response=UserOut,
    auth="users:manage",
)
def set_roles(user_id: int, body: SetRolesIn):
    user = db.session.get(User, user_id)
    if user is None:
        raise NotFound("User not found")
    return UserOut.from_user(service.set_user_roles(user, body.roles, current_user()))
