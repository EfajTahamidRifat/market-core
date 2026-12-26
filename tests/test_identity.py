from datetime import timedelta

from sqlalchemy import select

from app.common.time import utcnow
from app.extensions import db
from app.modules.audit.models import AuditLog
from app.modules.identity.models import AccessToken, OneTimeToken, User
from app.modules.identity.tokens import hash_token
from app.modules.notifications.models import Notification
from tests.factories import DEFAULT_PASSWORD


def _token_from_notification(template: str) -> str:
    n = (
        db.session.execute(
            select(Notification)
            .where(Notification.template == template)
            .order_by(Notification.id.desc())
        )
        .scalars()
        .first()
    )
    return n.context["link"].split("token=")[1]


def test_register_creates_unverified_user_and_queues_email(client, ctx, queued_notifications):
    res = client.post(
        "/api/v1/auth/register",
        json={"email": "New@Example.com", "password": "a good long password", "full_name": "Ann"},
    )
    assert res.status_code == 201
    assert res.json["email"] == "new@example.com"
    assert res.json["email_verified"] is False
    assert len(queued_notifications) == 1
    assert "password" not in res.json and "password_hash" not in res.json


def test_register_rejects_duplicate_email_case_insensitively(client, factory):
    factory.user(email="taken@example.com")
    res = client.post(
        "/api/v1/auth/register",
        json={"email": "TAKEN@example.com", "password": "another password 1"},
    )
    assert res.status_code == 409
    assert res.json["error"]["code"] == "email_taken"


def test_register_enforces_password_policy(client, ctx):
    res = client.post("/api/v1/auth/register", json={"email": "a@example.com", "password": "short"})
    assert res.status_code == 422
    assert res.json["error"]["code"] == "validation_error"


def test_register_rejects_non_json_body(client, ctx):
    res = client.post("/api/v1/auth/register", data="email=x")
    assert res.status_code == 422
    assert res.json["error"]["code"] == "invalid_content_type"


def test_email_verification_flow(client, ctx):
    client.post(
        "/api/v1/auth/register", json={"email": "v@example.com", "password": "verify me please"}
    )
    token = _token_from_notification("verify_email")
    assert client.post("/api/v1/auth/verify-email", json={"token": token}).status_code == 200
    user = db.session.execute(select(User).where(User.email == "v@example.com")).scalar_one()
    assert user.email_verified
    # single use
    again = client.post("/api/v1/auth/verify-email", json={"token": token})
    assert again.status_code == 422
    assert again.json["error"]["code"] == "invalid_token"


def test_login_success_returns_token_and_me_works(client, factory):
    factory.user(email="me@example.com")
    res = client.post(
        "/api/v1/auth/login", json={"email": "me@example.com", "password": DEFAULT_PASSWORD}
    )
    assert res.status_code == 200
    token = res.json["access_token"]
    me = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json["email"] == "me@example.com"
    assert me.headers["Cache-Control"] == "no-store"
    stored = db.session.execute(select(AccessToken)).scalar_one()
    assert stored.token_hash == hash_token(token)  # raw token is never stored


def test_login_wrong_password_and_unknown_email_look_the_same(client, factory):
    factory.user(email="known@example.com")
    a = client.post(
        "/api/v1/auth/login", json={"email": "known@example.com", "password": "wrong pass 123"}
    )
    b = client.post(
        "/api/v1/auth/login", json={"email": "nobody@example.com", "password": "wrong pass 123"}
    )
    assert a.status_code == b.status_code == 401
    assert a.json == b.json


def test_account_locks_after_repeated_failures(client, factory, app):
    factory.user(email="lock@example.com")
    for _ in range(app.config["MAX_FAILED_LOGINS"]):
        client.post(
            "/api/v1/auth/login", json={"email": "lock@example.com", "password": "bad password!"}
        )
    res = client.post(
        "/api/v1/auth/login", json={"email": "lock@example.com", "password": DEFAULT_PASSWORD}
    )
    assert res.status_code == 401
    assert res.json["error"]["code"] == "account_locked"
    assert db.session.execute(select(AuditLog).where(AuditLog.action == "user.locked")).scalar_one()


def test_disabled_user_cannot_use_existing_token(client, factory):
    user = factory.user()
    headers = factory.headers(user)
    user.is_active = False
    db.session.commit()
    res = client.get("/api/v1/me", headers=headers)
    assert res.status_code == 401
    assert res.json["error"]["code"] == "account_disabled"


def test_expired_token_is_rejected(client, factory):
    user = factory.user()
    headers = factory.headers(user)
    token = db.session.execute(select(AccessToken)).scalar_one()
    token.expires_at = utcnow() - timedelta(seconds=1)
    db.session.commit()
    res = client.get("/api/v1/me", headers=headers)
    assert res.status_code == 401
    assert res.json["error"]["code"] == "invalid_token"


def test_logout_revokes_token(client, factory):
    user = factory.user()
    headers = factory.headers(user)
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204
    assert client.get("/api/v1/me", headers=headers).status_code == 401


def test_missing_or_malformed_auth_header(client, ctx):
    assert client.get("/api/v1/me").status_code == 401
    assert client.get("/api/v1/me", headers={"Authorization": "Basic abc"}).status_code == 401


def test_password_reset_flow_revokes_sessions(client, factory):
    user = factory.user(email="reset@example.com")
    old_headers = factory.headers(user)
    res = client.post("/api/v1/auth/password/forgot", json={"email": "reset@example.com"})
    assert res.status_code == 202
    token = _token_from_notification("password_reset")
    res = client.post(
        "/api/v1/auth/password/reset", json={"token": token, "new_password": "brand new secret"}
    )
    assert res.status_code == 200
    assert client.get("/api/v1/me", headers=old_headers).status_code == 401
    ok = client.post(
        "/api/v1/auth/login", json={"email": "reset@example.com", "password": "brand new secret"}
    )
    assert ok.status_code == 200


def test_password_reset_does_not_reveal_unknown_email(client, ctx, queued_notifications):
    res = client.post("/api/v1/auth/password/forgot", json={"email": "ghost@example.com"})
    assert res.status_code == 202
    assert queued_notifications == []


def test_expired_reset_token_is_rejected(client, factory):
    factory.user(email="exp@example.com")
    client.post("/api/v1/auth/password/forgot", json={"email": "exp@example.com"})
    token = _token_from_notification("password_reset")
    row = db.session.execute(
        select(OneTimeToken).where(OneTimeToken.purpose == "reset_password")
    ).scalar_one()
    row.expires_at = utcnow() - timedelta(minutes=1)
    db.session.commit()
    res = client.post(
        "/api/v1/auth/password/reset", json={"token": token, "new_password": "another secret 9"}
    )
    assert res.status_code == 422


def test_new_reset_request_invalidates_old_token(client, factory):
    factory.user(email="two@example.com")
    client.post("/api/v1/auth/password/forgot", json={"email": "two@example.com"})
    first = _token_from_notification("password_reset")
    client.post("/api/v1/auth/password/forgot", json={"email": "two@example.com"})
    res = client.post(
        "/api/v1/auth/password/reset", json={"token": first, "new_password": "another secret 9"}
    )
    assert res.status_code == 422


def test_change_password_requires_current_password(client, factory):
    user = factory.user()
    headers = factory.headers(user)
    res = client.post(
        "/api/v1/auth/password/change",
        json={"current_password": "wrong one 123", "new_password": "next secret 123"},
        headers=headers,
    )
    assert res.status_code == 401


def test_admin_role_endpoints_require_permission(client, factory):
    customer = factory.user()
    admin = factory.user(roles=["admin"])
    assert client.get("/api/v1/admin/roles", headers=factory.headers(customer)).status_code == 403
    res = client.get("/api/v1/admin/roles", headers=factory.headers(admin))
    assert res.status_code == 200
    assert {r["name"] for r in res.json} >= {"admin", "support"}


def test_admin_can_assign_roles_and_it_is_audited(client, factory):
    admin = factory.user(roles=["admin"])
    target = factory.user()
    res = client.put(
        f"/api/v1/admin/users/{target.id}/roles",
        json={"roles": ["support"]},
        headers=factory.headers(admin),
    )
    assert res.status_code == 200
    assert res.json["roles"] == ["support"]
    entry = db.session.execute(
        select(AuditLog).where(AuditLog.action == "user.roles_changed")
    ).scalar_one()
    assert entry.actor_id == admin.id


def test_admin_cannot_remove_own_admin_role(client, factory):
    admin = factory.user(roles=["admin"])
    res = client.put(
        f"/api/v1/admin/users/{admin.id}/roles", json={"roles": []}, headers=factory.headers(admin)
    )
    assert res.status_code == 422


def test_support_role_cannot_escalate(client, factory):
    support = factory.user(roles=["support"])
    res = client.put(
        f"/api/v1/admin/users/{support.id}/roles",
        json={"roles": ["admin"]},
        headers=factory.headers(support),
    )
    assert res.status_code == 403
