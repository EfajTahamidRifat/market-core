"""Checkout, payment webhooks, reconciliation and the adversarial cases around them."""

from __future__ import annotations

import threading
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.common.time import utcnow
from app.extensions import db
from app.modules.cart.models import CartItem
from app.modules.inventory.models import InventoryItem, InventoryReservation
from app.modules.notifications.models import Notification
from app.modules.orders.models import Order
from app.modules.payments.models import Payment, PaymentEvent
from app.modules.payments.providers import get_provider
from app.modules.promotions.models import Coupon, CouponRedemption
from app.modules.refunds.models import Refund
from tests.helpers import add_to_cart, checkout, payment_event, send_webhook


@pytest.fixture
def shop(factory):
    user = factory.user()
    headers = factory.headers(user)
    address = factory.address(user)
    factory.shipping_method("standard", base_rate=500)
    factory.tax_rate("US", rate_bp=1000)
    product = factory.product(price=5000, stock=3)
    return {
        "user": user,
        "headers": headers,
        "address": address,
        "product": product,
        "variant": product.variants[0],
    }


def _stock(variant_id):
    db.session.expire_all()
    return db.session.get(InventoryItem, variant_id)


def _payment_for(number):
    db.session.expire_all()
    return (
        db.session.execute(
            select(Payment).join(Order, Order.id == Payment.order_id).where(Order.number == number)
        )
        .scalars()
        .first()
    )


def _order(number):
    db.session.expire_all()
    return db.session.execute(select(Order).where(Order.number == number)).scalar_one()


def _place(client, shop, qty=1, **kw):
    add_to_cart(client, shop["headers"], shop["variant"].id, qty)
    res = checkout(client, shop["headers"], shop["address"].id, **kw)
    assert res.status_code == 201, res.json
    return res.json


def test_checkout_computes_totals_on_server_and_reserves_stock(client, shop):
    data = _place(client, shop, qty=2)
    order = data["order"]
    # 2 x 50.00 + 5.00 shipping + 10% tax on goods (10.00)
    assert order["subtotal"] == 10000
    assert order["shipping_total"] == 500
    assert order["tax_total"] == 1000
    assert order["grand_total"] == 11500
    assert order["status"] == "payment_pending"
    assert data["payment_client_secret"]
    item = _stock(shop["variant"].id)
    assert (item.on_hand, item.reserved) == (3, 2)
    assert _payment_for(order["number"]).amount == 11500


def test_successful_payment_webhook_marks_order_paid(client, shop, queued_notifications):
    number = _place(client, shop)["order"]["number"]
    payment = _payment_for(number)
    get_provider().mark(payment.provider_payment_id, "succeeded")
    res = send_webhook(client, payment_event(payment.provider_payment_id, amount=payment.amount))
    assert res.status_code == 200
    assert res.json["outcome"] == "paid"
    order = _order(number)
    assert order.status == "paid" and order.paid_at is not None
    item = _stock(shop["variant"].id)
    assert (item.on_hand, item.reserved) == (2, 0)
    assert db.session.execute(select(func.count()).select_from(CartItem)).scalar_one() == 0
    templates = [db.session.get(Notification, i).template for i in queued_notifications]
    assert "order_confirmed" in templates


def test_browser_cannot_confirm_payment(client, shop):
    """There is no endpoint that marks an order paid from client input."""
    number = _place(client, shop)["order"]["number"]
    status = client.get(f"/api/v1/orders/{number}/payment", headers=shop["headers"]).json
    assert status["order_status"] == "payment_pending"
    # A webhook without a valid signature is rejected.
    payment = _payment_for(number)
    res = send_webhook(client, payment_event(payment.provider_payment_id), secret="wrong")
    assert res.status_code == 400
    assert _order(number).status == "payment_pending"


def test_old_signed_webhook_is_rejected_as_replay(client, shop):
    number = _place(client, shop)["order"]["number"]
    payment = _payment_for(number)
    old = int((utcnow() - timedelta(hours=1)).timestamp())
    res = send_webhook(client, payment_event(payment.provider_payment_id), timestamp=old)
    assert res.status_code == 400


def test_duplicate_webhook_is_processed_once(client, shop):
    number = _place(client, shop)["order"]["number"]
    payment = _payment_for(number)
    event = payment_event(payment.provider_payment_id, amount=payment.amount, event_id="evt_dup_1")
    first = send_webhook(client, event)
    second = send_webhook(client, event)
    assert first.json["outcome"] == "paid"
    assert second.json["outcome"] == "duplicate_event"
    item = _stock(shop["variant"].id)
    assert item.on_hand == 2  # stock taken once
    assert db.session.execute(select(func.count()).select_from(PaymentEvent)).scalar_one() == 1


def test_same_payment_succeeded_twice_with_different_event_ids(client, shop):
    number = _place(client, shop)["order"]["number"]
    payment = _payment_for(number)
    send_webhook(client, payment_event(payment.provider_payment_id, amount=payment.amount))
    again = send_webhook(client, payment_event(payment.provider_payment_id, amount=payment.amount))
    assert again.json["outcome"] == "duplicate"
    assert _stock(shop["variant"].id).on_hand == 2


def test_amount_mismatch_holds_payment_for_review(client, shop):
    number = _place(client, shop)["order"]["number"]
    payment = _payment_for(number)
    res = send_webhook(client, payment_event(payment.provider_payment_id, amount=1))
    assert res.json["outcome"] == "amount_mismatch"
    assert _order(number).status == "payment_pending"
    assert _payment_for(number).status == "review"


def test_modified_browser_price_is_ignored(client, shop):
    add_to_cart(client, shop["headers"], shop["variant"].id, 1)
    res = checkout(client, shop["headers"], shop["address"].id, grand_total=1, unit_price=1)
    assert res.status_code == 201
    assert res.json["order"]["grand_total"] == 6000  # 50 + 5 shipping + 5 tax
    assert _payment_for(res.json["order"]["number"]).amount == 6000


def test_expected_total_mismatch_stops_checkout(client, shop):
    add_to_cart(client, shop["headers"], shop["variant"].id, 1)
    res = checkout(client, shop["headers"], shop["address"].id, expected_total=100)
    assert res.status_code == 409
    assert res.json["error"]["code"] == "price_changed"
    assert _stock(shop["variant"].id).reserved == 0


def test_repeated_checkout_with_same_key_returns_same_order(client, shop):
    add_to_cart(client, shop["headers"], shop["variant"].id, 1)
    first = checkout(client, shop["headers"], shop["address"].id, key="checkout-key-123")
    second = checkout(client, shop["headers"], shop["address"].id, key="checkout-key-123")
    assert first.status_code == 201 and second.status_code == 201
    assert second.json["replayed"] is True
    assert first.json["order"]["number"] == second.json["order"]["number"]
    assert db.session.execute(select(func.count()).select_from(Order)).scalar_one() == 1
    assert _stock(shop["variant"].id).reserved == 1


def test_idempotency_key_reused_for_different_request(client, shop, factory):
    add_to_cart(client, shop["headers"], shop["variant"].id, 1)
    checkout(client, shop["headers"], shop["address"].id, key="checkout-key-456")
    factory.shipping_method("express", base_rate=1500)
    res = checkout(
        client, shop["headers"], shop["address"].id, method="express", key="checkout-key-456"
    )
    assert res.status_code == 422
    assert res.json["error"]["code"] == "idempotency_key_reused"


def test_checkout_requires_idempotency_key(client, shop):
    add_to_cart(client, shop["headers"], shop["variant"].id, 1)
    res = client.post(
        "/api/v1/checkout",
        json={"address_id": shop["address"].id, "shipping_method": "standard"},
        headers=shop["headers"],
    )
    assert res.status_code == 422
    assert res.json["error"]["code"] == "idempotency_key_required"


def test_checkout_requires_verified_email(client, factory, shop):
    user = factory.user(verified=False)
    headers = factory.headers(user)
    address = factory.address(user)
    add_to_cart(client, headers, shop["variant"].id, 1)
    res = checkout(client, headers, address.id)
    assert res.status_code == 403
    assert res.json["error"]["code"] == "email_unverified"


def test_checkout_with_someone_elses_address_is_refused(client, factory, shop):
    other = factory.user()
    other_address = factory.address(other)
    add_to_cart(client, shop["headers"], shop["variant"].id, 1)
    res = checkout(client, shop["headers"], other_address.id)
    assert res.status_code == 404


def test_out_of_stock_checkout_rolls_back(client, shop):
    add_to_cart(client, shop["headers"], shop["variant"].id, 3)
    item = _stock(shop["variant"].id)
    item.on_hand = 2
    db.session.commit()
    res = checkout(client, shop["headers"], shop["address"].id)
    assert res.status_code == 422
    assert res.json["error"]["code"] == "cart_has_problems"
    assert db.session.execute(select(func.count()).select_from(Order)).scalar_one() == 0


def test_payment_provider_failure_releases_stock(client, shop):
    get_provider().fail_next = "create"
    add_to_cart(client, shop["headers"], shop["variant"].id, 1)
    res = checkout(client, shop["headers"], shop["address"].id)
    assert res.status_code == 503
    assert res.json["error"]["code"] == "payment_provider_unavailable"
    assert _stock(shop["variant"].id).reserved == 0
    order = db.session.execute(select(Order)).scalar_one()
    assert order.status == "cancelled"


def test_database_failure_during_checkout_leaves_nothing_behind(client, shop, monkeypatch):
    from app.modules.inventory import service as inventory

    def broken_reserve(*args, **kwargs):
        raise RuntimeError("connection lost")

    monkeypatch.setattr(inventory, "reserve", broken_reserve)
    add_to_cart(client, shop["headers"], shop["variant"].id, 1)
    res = checkout(client, shop["headers"], shop["address"].id, key="db-failure-key-1")
    assert res.status_code == 500
    db.session.rollback()
    assert db.session.execute(select(func.count()).select_from(Order)).scalar_one() == 0
    assert _stock(shop["variant"].id).reserved == 0
    monkeypatch.undo()
    retry = checkout(client, shop["headers"], shop["address"].id, key="db-failure-key-1")
    assert retry.status_code == 201  # the key was released, so a retry works


def test_coupon_discount_and_redemption(client, shop, factory):
    factory.coupon("SAVE10", kind="percent", value=10)
    data = _place(client, shop, coupon_code="save10")
    order = data["order"]
    assert order["discount_total"] == 500
    assert order["tax_total"] == 450  # tax on discounted goods
    assert order["grand_total"] == 5000 - 500 + 500 + 450
    coupon = db.session.execute(select(Coupon)).scalar_one()
    assert coupon.times_redeemed == 1
    payment = _payment_for(order["number"])
    send_webhook(client, payment_event(payment.provider_payment_id, amount=payment.amount))
    db.session.expire_all()
    assert db.session.execute(select(CouponRedemption)).scalar_one().status == "redeemed"


def test_coupon_per_customer_limit(client, shop, factory):
    factory.coupon("ONCE", kind="fixed", value=1000, per_customer_limit=1)
    _place(client, shop, coupon_code="ONCE")
    add_to_cart(client, shop["headers"], shop["variant"].id, 1)
    res = checkout(client, shop["headers"], shop["address"].id, coupon_code="ONCE")
    assert res.status_code == 422
    assert res.json["error"]["code"] == "coupon_invalid"


def test_free_shipping_coupon(client, shop, factory):
    factory.coupon("SHIPFREE", kind="free_shipping", value=0)
    order = _place(client, shop, coupon_code="SHIPFREE")["order"]
    assert order["shipping_total"] == 0


def test_expired_reservation_cancels_order_and_releases_stock(client, shop, app):
    from app.modules.checkout.service import expire_stale_orders

    number = _place(client, shop)["order"]["number"]
    db.session.execute(
        InventoryReservation.__table__.update().values(expires_at=utcnow() - timedelta(minutes=1))
    )
    db.session.commit()
    assert expire_stale_orders() == 1
    order = _order(number)
    assert order.status == "cancelled"
    assert _stock(shop["variant"].id).reserved == 0
    assert (
        get_provider().retrieve_payment(_payment_for(number).provider_payment_id).status
        == "canceled"
    )


def test_expiry_honours_payment_that_succeeded_without_webhook(client, shop):
    from app.modules.checkout.service import expire_stale_orders

    number = _place(client, shop)["order"]["number"]
    get_provider().mark(_payment_for(number).provider_payment_id, "succeeded")
    db.session.execute(
        InventoryReservation.__table__.update().values(expires_at=utcnow() - timedelta(minutes=1))
    )
    db.session.commit()
    expire_stale_orders()
    assert _order(number).status == "paid"
    assert _stock(shop["variant"].id).on_hand == 2


def test_delayed_webhook_after_expiry_reserves_again_when_stock_exists(client, shop):
    from app.modules.checkout.service import expire_stale_orders

    number = _place(client, shop)["order"]["number"]
    db.session.execute(
        InventoryReservation.__table__.update().values(expires_at=utcnow() - timedelta(minutes=1))
    )
    db.session.commit()
    expire_stale_orders()
    assert _order(number).status == "cancelled"
    payment = _payment_for(number)
    res = send_webhook(client, payment_event(payment.provider_payment_id, amount=payment.amount))
    assert res.json["outcome"] == "late_payment_accepted"
    assert _order(number).status == "paid"
    assert _stock(shop["variant"].id).on_hand == 2


def test_delayed_webhook_after_expiry_refunds_when_stock_is_gone(client, shop):
    from app.modules.checkout.service import expire_stale_orders

    number = _place(client, shop, qty=3)["order"]["number"]
    db.session.execute(
        InventoryReservation.__table__.update().values(expires_at=utcnow() - timedelta(minutes=1))
    )
    db.session.commit()
    expire_stale_orders()
    item = _stock(shop["variant"].id)
    item.on_hand = 1  # someone else bought the rest
    db.session.commit()
    payment = _payment_for(number)
    get_provider().mark(payment.provider_payment_id, "succeeded")
    res = send_webhook(client, payment_event(payment.provider_payment_id, amount=payment.amount))
    assert res.json["outcome"] == "late_payment_refunded"
    order = _order(number)
    assert order.status == "cancelled"
    refund = db.session.execute(select(Refund)).scalar_one()
    assert refund.status == "succeeded" and refund.amount == order.grand_total
    assert order.refunded_total == order.grand_total
    assert _stock(shop["variant"].id).on_hand == 1


def test_reconciliation_finds_success_when_webhook_never_arrives(client, shop):
    from app.modules.payments.service import reconcile_pending_payments

    number = _place(client, shop)["order"]["number"]
    get_provider().mark(_payment_for(number).provider_payment_id, "succeeded")
    reconcile_pending_payments(older_than=timedelta(0))
    assert _order(number).status == "paid"


def test_failed_payment_keeps_order_open_for_retry(client, shop):
    number = _place(client, shop)["order"]["number"]
    payment = _payment_for(number)
    res = send_webhook(
        client,
        payment_event(payment.provider_payment_id, kind="payment.failed", error="Card declined"),
    )
    assert res.json["outcome"] == "failed"
    assert _order(number).status == "payment_pending"
    status = client.get(f"/api/v1/orders/{number}/payment", headers=shop["headers"]).json
    assert status["payment_status"] == "failed"
    assert status["client_secret"]  # the customer can try another card


def test_customer_cancel_unpaid_order(client, shop):
    number = _place(client, shop)["order"]["number"]
    res = client.post(f"/api/v1/orders/{number}/cancel", headers=shop["headers"])
    assert res.status_code == 200
    assert res.json["status"] == "cancelled"
    assert _stock(shop["variant"].id).reserved == 0


def test_customer_cancel_when_payment_already_succeeded(client, shop):
    number = _place(client, shop)["order"]["number"]
    get_provider().mark(_payment_for(number).provider_payment_id, "succeeded")
    res = client.post(f"/api/v1/orders/{number}/cancel", headers=shop["headers"])
    assert res.status_code == 422
    assert _order(number).status == "paid"


def test_two_customers_buying_the_last_unit(app, factory):
    """Both customers check out at the same moment; exactly one gets the item."""
    from app.modules.checkout import service as checkout_service
    from app.modules.identity.models import User

    factory.shipping_method("standard")
    product = factory.product(price=1000, stock=1)
    variant_id = product.variants[0].id
    users = []
    for _ in range(2):
        u = factory.user()
        a = factory.address(u)
        from app.modules.cart.service import get_user_cart, set_quantity

        set_quantity(get_user_cart(u.id), variant_id, 1)
        users.append((u.id, a.id))

    barrier = threading.Barrier(2)
    results: list[str] = []

    def buy(user_id, address_id):
        with app.app_context():
            user = db.session.get(User, user_id)
            barrier.wait()
            try:
                checkout_service.checkout(
                    user,
                    {"address_id": address_id, "shipping_method": "standard"},
                    f"race-key-{user_id}-abcdef",
                )
                results.append("ok")
            except Exception as exc:
                results.append(getattr(exc, "code", type(exc).__name__))
            finally:
                db.session.remove()

    threads = [threading.Thread(target=buy, args=u) for u in users]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["ok", "out_of_stock"]
    item = _stock(variant_id)
    assert (item.on_hand, item.reserved) == (1, 1)


def test_coupon_usage_limit_holds_under_concurrency(app, factory):
    from app.modules.checkout import service as checkout_service
    from app.modules.identity.models import User

    factory.shipping_method("standard")
    factory.coupon("LIMITED", kind="fixed", value=100, usage_limit=1)
    product = factory.product(price=1000, stock=10)
    variant_id = product.variants[0].id
    users = []
    for _ in range(3):
        u = factory.user()
        a = factory.address(u)
        from app.modules.cart.service import get_user_cart, set_quantity

        set_quantity(get_user_cart(u.id), variant_id, 1)
        users.append((u.id, a.id))
    barrier = threading.Barrier(3)
    results: list[str] = []

    def buy(user_id, address_id):
        with app.app_context():
            user = db.session.get(User, user_id)
            barrier.wait()
            try:
                checkout_service.checkout(
                    user,
                    {
                        "address_id": address_id,
                        "shipping_method": "standard",
                        "coupon_code": "LIMITED",
                    },
                    f"coupon-key-{user_id}-abcdef",
                )
                results.append("ok")
            except Exception as exc:
                results.append(getattr(exc, "code", type(exc).__name__))
            finally:
                db.session.remove()

    threads = [threading.Thread(target=buy, args=u) for u in users]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count("ok") == 1
    assert db.session.execute(select(Coupon)).scalar_one().times_redeemed == 1


def test_duplicate_payment_for_paid_order_is_refunded(client, shop, app):
    """A second successful payment for the same order is refunded automatically."""
    from app.modules.payments.models import Payment as PaymentModel

    number = _place(client, shop)["order"]["number"]
    payment = _payment_for(number)
    send_webhook(client, payment_event(payment.provider_payment_id, amount=payment.amount))
    provider = get_provider()
    extra = provider.create_payment(
        amount=payment.amount,
        currency="usd",
        idempotency_key="extra-attempt",
        metadata={},
        receipt_email=None,
    )
    db.session.add(
        PaymentModel(
            order_id=payment.order_id,
            provider="fake",
            provider_payment_id=extra.id,
            amount=payment.amount,
            currency="usd",
            idempotency_key="extra-attempt",
        )
    )
    db.session.commit()
    provider.mark(extra.id, "succeeded")
    res = send_webhook(client, payment_event(extra.id, amount=payment.amount))
    assert res.json["outcome"] == "duplicate_payment_refunded"
    order = _order(number)
    assert order.status == "paid" and order.refunded_total == 0
    assert db.session.execute(select(Refund)).scalar_one().status == "succeeded"
