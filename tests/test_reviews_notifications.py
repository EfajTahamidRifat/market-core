"""Reviews, wishlist, notification delivery and background jobs."""

from __future__ import annotations

from sqlalchemy import select

from app.extensions import db
from app.modules.notifications import mailer
from app.modules.notifications.models import Notification
from app.modules.notifications.service import deliver, queue_email
from app.modules.orders.models import Order, OrderItem


def _delivered_purchase(factory, user, product):
    order = Order(
        number=f"MC-R{factory.seq()}",
        user_id=user.id,
        email=user.email,
        status="delivered",
        currency="usd",
        subtotal=100,
        grand_total=100,
        shipping_method_code="s",
        shipping_method_name="S",
        shipping_address={"full_name": "A"},
    )
    order.items.append(
        OrderItem(
            product_id=product.id,
            variant_id=product.variants[0].id,
            product_name=product.name,
            sku="X",
            unit_price=100,
            quantity=1,
            line_total=100,
        )
    )
    db.session.add(order)
    db.session.commit()


def test_only_verified_buyers_can_review(client, factory):
    product = factory.product()
    buyer, stranger = factory.user(full_name="Rina Das"), factory.user()
    _delivered_purchase(factory, buyer, product)
    url = f"/api/v1/products/{product.slug}/reviews"
    assert (
        client.post(url, json={"rating": 5}, headers=factory.headers(stranger)).status_code == 422
    )
    res = client.post(
        url,
        json={"rating": 4, "title": "Good", "body": "<b>nice</b>"},
        headers=factory.headers(buyer),
    )
    assert res.status_code == 201 and res.json["status"] == "pending"
    assert res.json["author"] == "Rina"  # no surname or email exposed
    dup = client.post(url, json={"rating": 3}, headers=factory.headers(buyer))
    assert dup.status_code == 409


def test_reviews_show_after_moderation(client, factory):
    product = factory.product()
    buyer = factory.user()
    _delivered_purchase(factory, buyer, product)
    review = client.post(
        f"/api/v1/products/{product.slug}/reviews",
        json={"rating": 5},
        headers=factory.headers(buyer),
    ).json
    assert client.get(f"/api/v1/products/{product.slug}/reviews").json["total"] == 0
    mod = factory.headers(factory.user(roles=["support"]))
    assert (
        client.post(f"/api/v1/admin/reviews/{review['id']}/approve", headers=mod).status_code == 200
    )
    assert client.get(f"/api/v1/products/{product.slug}/reviews").json["total"] == 1
    detail = client.get(f"/api/v1/products/{product.slug}").json
    assert detail["rating"] == {"average": 5.0, "count": 1}


def test_review_rating_range(client, factory):
    product = factory.product()
    buyer = factory.user()
    _delivered_purchase(factory, buyer, product)
    res = client.post(
        f"/api/v1/products/{product.slug}/reviews",
        json={"rating": 6},
        headers=factory.headers(buyer),
    )
    assert res.status_code == 422


def test_wishlist(client, factory):
    headers = factory.headers(factory.user())
    p = factory.product()
    assert (
        client.post("/api/v1/me/wishlist", json={"product_id": p.id}, headers=headers).status_code
        == 204
    )
    client.post("/api/v1/me/wishlist", json={"product_id": p.id}, headers=headers)  # idempotent
    items = client.get("/api/v1/me/wishlist", headers=headers).json
    assert [i["product_id"] for i in items] == [p.id]
    client.delete(f"/api/v1/me/wishlist/{p.id}", headers=headers)
    assert client.get("/api/v1/me/wishlist", headers=headers).json == []
    draft = factory.product(status="draft")
    assert (
        client.post(
            "/api/v1/me/wishlist", json={"product_id": draft.id}, headers=headers
        ).status_code
        == 404
    )


def test_notification_delivery_marks_sent(ctx, factory):
    user = factory.user()
    n = queue_email(
        user.email,
        "order_shipped",
        {"order_number": "MC-1", "name": "A", "carrier": "DHL", "tracking_number": "T"},
    )
    db.session.commit()
    assert deliver(n.id) == "sent"
    assert mailer.OUTBOX[-1]["Subject"] == "Order MC-1 has shipped"
    assert deliver(n.id) == "sent"  # second delivery does not resend
    assert len(mailer.OUTBOX) == 1


def test_notification_failure_is_recorded_then_marked_failed(ctx, factory, monkeypatch):
    import pytest

    from app.modules.notifications import service

    def boom(*a, **k):
        raise ConnectionError("SMTP down")

    monkeypatch.setattr(service, "send_email", boom)
    n = queue_email("x@example.com", "order_delivered", {"order_number": "MC-2"})
    db.session.commit()
    for _ in range(service.MAX_ATTEMPTS - 1):
        with pytest.raises(ConnectionError):
            deliver(n.id)
    assert deliver(n.id) == "failed"
    row = db.session.get(Notification, n.id)
    assert row.attempts == service.MAX_ATTEMPTS and "SMTP down" in row.last_error


def test_notifications_are_not_dispatched_on_rollback(ctx, queued_notifications):
    queue_email("y@example.com", "order_delivered", {"order_number": "MC-3"})
    db.session.rollback()
    assert queued_notifications == []
    assert db.session.execute(select(Notification)).first() is None


def test_notifications_are_dispatched_after_commit(ctx, queued_notifications):
    n = queue_email("z@example.com", "order_delivered", {"order_number": "MC-4"})
    assert queued_notifications == []
    db.session.commit()
    assert queued_notifications == [n.id]


def test_template_injection_is_not_evaluated(ctx):
    from app.modules.notifications.templates import render

    subject, body = render("order_cancelled", {"order_number": "{name.__class__}", "reason": "{0}"})
    assert "{name.__class__}" in subject and "{0}" in body


def test_background_tasks_run_inside_app_context(app, ctx, factory):
    from app.tasks import (
        expire_reservations_task,
        purge_expired_tokens_task,
        retry_notifications_task,
    )

    assert expire_reservations_task.run() == 0
    assert purge_expired_tokens_task.run() == 0
    assert retry_notifications_task.run() == 0


def test_send_notification_task_retries_on_failure(app, ctx, monkeypatch):
    import pytest
    from celery.exceptions import Retry

    from app import tasks
    from app.modules.notifications import service

    monkeypatch.setattr(service, "send_email", lambda *a: (_ for _ in ()).throw(OSError("down")))
    n = queue_email("r@example.com", "order_delivered", {"order_number": "MC-5"})
    db.session.commit()
    monkeypatch.setattr(
        tasks.send_notification_task, "retry", lambda exc, countdown: Retry(exc=exc)
    )
    with pytest.raises(Retry):
        tasks.send_notification_task.run(n.id)


def test_console_mail_shows_body_only_in_development(app, ctx, caplog):
    app.config["MAIL_BACKEND"] = "console"
    try:
        for env, shown in [("development", True), ("staging", False), ("production", False)]:
            app.config["APP_ENV"] = env
            caplog.clear()
            with caplog.at_level("INFO"):
                mailer.send_email("a@example.com", "Confirm", "Open /verify-email?token=abc")
            record = next(r for r in caplog.records if r.getMessage() == "email_console")
            assert hasattr(record, "body") is shown, env
    finally:
        app.config["MAIL_BACKEND"] = "memory"
        app.config["APP_ENV"] = "development"
