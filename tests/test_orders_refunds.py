"""Order lifecycle, fulfilment, cancellation and refunds."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.extensions import db
from app.modules.inventory.models import InventoryItem
from app.modules.orders.models import Order
from app.modules.payments.models import Payment
from app.modules.refunds.models import Refund
from tests.helpers import add_to_cart, checkout, payment_event, send_webhook


@pytest.fixture
def paid_order(client, factory, fake_provider):
    user = factory.user()
    headers = factory.headers(user)
    address = factory.address(user)
    factory.shipping_method("standard", base_rate=500)
    product = factory.product(price=2000, stock=5)
    add_to_cart(client, headers, product.variants[0].id, 2)
    number = checkout(client, headers, address.id).json["order"]["number"]
    payment = db.session.execute(select(Payment)).scalar_one()
    fake_provider.mark(payment.provider_payment_id, "succeeded")
    send_webhook(client, payment_event(payment.provider_payment_id, amount=payment.amount))
    order = db.session.execute(select(Order).where(Order.number == number)).scalar_one()
    staff = factory.user(roles=["manager"])
    return {
        "user": user,
        "headers": headers,
        "number": number,
        "order_id": order.id,
        "staff_headers": factory.headers(staff),
        "variant_id": product.variants[0].id,
        "total": order.grand_total,
        "product": product,
    }


def _order(order_id):
    db.session.expire_all()
    return db.session.get(Order, order_id)


def test_fulfilment_flow_with_tracking(client, paid_order):
    oid, staff = paid_order["order_id"], paid_order["staff_headers"]
    assert client.post(f"/api/v1/admin/orders/{oid}/processing", headers=staff).status_code == 200
    res = client.post(
        f"/api/v1/admin/orders/{oid}/ship",
        headers=staff,
        json={"carrier": "DHL", "tracking_number": "TRK123"},
    )
    assert res.status_code == 200 and res.json["status"] == "shipped"
    res = client.post(f"/api/v1/admin/orders/{oid}/deliver", headers=staff)
    assert res.json["status"] == "delivered"
    mine = client.get(f"/api/v1/orders/{paid_order['number']}", headers=paid_order["headers"]).json
    assert mine["shipments"][0]["tracking_number"] == "TRK123"
    assert mine["shipments"][0]["status"] == "delivered"
    assert [h["to_status"] for h in mine["history"]] == [
        "pending",
        "payment_pending",
        "paid",
        "processing",
        "shipped",
        "delivered",
    ]


def test_invalid_transition_is_rejected(client, paid_order):
    oid, staff = paid_order["order_id"], paid_order["staff_headers"]
    res = client.post(f"/api/v1/admin/orders/{oid}/deliver", headers=staff)
    assert res.status_code == 422
    assert res.json["error"]["code"] == "invalid_transition"
    assert _order(oid).status == "paid"


def test_ship_rejects_non_https_tracking_url(client, paid_order):
    res = client.post(
        f"/api/v1/admin/orders/{paid_order['order_id']}/ship",
        headers=paid_order["staff_headers"],
        json={"carrier": "DHL", "tracking_number": "T1", "tracking_url": "javascript:alert(1)"},
    )
    assert res.status_code == 422


def test_customer_cannot_see_another_customers_order(client, paid_order, factory):
    other = factory.user()
    res = client.get(f"/api/v1/orders/{paid_order['number']}", headers=factory.headers(other))
    assert res.status_code == 404


def test_customer_cannot_use_admin_order_endpoints(client, paid_order):
    oid = paid_order["order_id"]
    for path in (f"/api/v1/admin/orders/{oid}", "/api/v1/admin/orders"):
        assert client.get(path, headers=paid_order["headers"]).status_code == 403
    res = client.post(
        f"/api/v1/admin/orders/{oid}/ship",
        headers=paid_order["headers"],
        json={"carrier": "X", "tracking_number": "Y"},
    )
    assert res.status_code == 403


def test_support_role_can_read_but_not_change_orders(client, paid_order, factory):
    support = factory.headers(factory.user(roles=["support"]))
    oid = paid_order["order_id"]
    assert client.get(f"/api/v1/admin/orders/{oid}", headers=support).status_code == 200
    assert client.post(f"/api/v1/admin/orders/{oid}/processing", headers=support).status_code == 403


def test_paid_order_cannot_be_cancelled_by_customer(client, paid_order):
    res = client.post(
        f"/api/v1/orders/{paid_order['number']}/cancel", headers=paid_order["headers"]
    )
    assert res.status_code == 422


def test_full_refund_request_approved_with_restock(client, paid_order):
    number, headers, staff = (
        paid_order["number"],
        paid_order["headers"],
        paid_order["staff_headers"],
    )
    res = client.post(
        f"/api/v1/orders/{number}/refund-request", headers=headers, json={"reason": "Wrong size"}
    )
    assert res.status_code == 201
    refund_id = res.json["id"]
    assert _order(paid_order["order_id"]).status == "refund_pending"
    res = client.post(
        f"/api/v1/admin/refunds/{refund_id}/approve", headers=staff, json={"restock": True}
    )
    assert res.status_code == 200 and res.json["status"] == "succeeded"
    order = _order(paid_order["order_id"])
    assert order.status == "refunded" and order.refunded_total == paid_order["total"]
    assert db.session.get(InventoryItem, paid_order["variant_id"]).on_hand == 5


def test_partial_refund_returns_order_to_previous_status(client, paid_order):
    number, headers, staff = (
        paid_order["number"],
        paid_order["headers"],
        paid_order["staff_headers"],
    )
    refund_id = client.post(
        f"/api/v1/orders/{number}/refund-request",
        headers=headers,
        json={"reason": "One item damaged", "amount": 1000},
    ).json["id"]
    client.post(f"/api/v1/admin/refunds/{refund_id}/approve", headers=staff, json={})
    order = _order(paid_order["order_id"])
    assert order.status == "paid" and order.refunded_total == 1000


def test_partial_refund_cannot_restock(client, paid_order):
    number, headers, staff = (
        paid_order["number"],
        paid_order["headers"],
        paid_order["staff_headers"],
    )
    refund_id = client.post(
        f"/api/v1/orders/{number}/refund-request",
        headers=headers,
        json={"reason": "Partial", "amount": 100},
    ).json["id"]
    res = client.post(
        f"/api/v1/admin/refunds/{refund_id}/approve", headers=staff, json={"restock": True}
    )
    assert res.status_code == 422


def test_refund_rejected_restores_status(client, paid_order):
    number, headers, staff = (
        paid_order["number"],
        paid_order["headers"],
        paid_order["staff_headers"],
    )
    refund_id = client.post(
        f"/api/v1/orders/{number}/refund-request", headers=headers, json={"reason": "Changed mind"}
    ).json["id"]
    res = client.post(
        f"/api/v1/admin/refunds/{refund_id}/reject",
        headers=staff,
        json={"note": "Outside return window"},
    )
    assert res.json["status"] == "rejected"
    assert _order(paid_order["order_id"]).status == "paid"


def test_refund_more_than_paid_is_refused(client, paid_order):
    res = client.post(
        f"/api/v1/orders/{paid_order['number']}/refund-request",
        headers=paid_order["headers"],
        json={"reason": "Too much", "amount": paid_order["total"] + 1},
    )
    assert res.status_code == 422
    assert res.json["error"]["code"] == "invalid_refund_amount"


def test_only_one_open_refund_request(client, paid_order):
    number, headers = paid_order["number"], paid_order["headers"]
    client.post(
        f"/api/v1/orders/{number}/refund-request", headers=headers, json={"reason": "First"}
    )
    res = client.post(
        f"/api/v1/orders/{number}/refund-request", headers=headers, json={"reason": "Second"}
    )
    assert res.status_code == 422


def test_provider_refund_error_is_recorded_and_can_be_retried(client, paid_order, fake_provider):
    staff = paid_order["staff_headers"]
    fake_provider.fail_next = "refund"
    res = client.post(
        f"/api/v1/admin/orders/{paid_order['order_id']}/refunds",
        headers=staff,
        json={"amount": 500, "reason": "Goodwill"},
    )
    assert res.status_code == 201
    assert res.json["status"] == "pending" and res.json["failure_reason"]
    from datetime import timedelta

    from app.modules.refunds.service import reconcile_pending_refunds

    reconcile_pending_refunds(older_than=timedelta(0))
    db.session.expire_all()
    assert db.session.execute(select(Refund)).scalar_one().status == "succeeded"
    assert _order(paid_order["order_id"]).refunded_total == 500


def test_refund_webhook_for_pending_refund(client, paid_order, fake_provider, monkeypatch):
    from dataclasses import replace

    original = fake_provider.create_refund

    def pending_refund(**kw):
        return replace(original(**kw), status="pending")

    monkeypatch.setattr(fake_provider, "create_refund", pending_refund)
    res = client.post(
        f"/api/v1/admin/orders/{paid_order['order_id']}/refunds",
        headers=paid_order["staff_headers"],
        json={"amount": 700, "reason": "Late"},
    )
    assert res.json["status"] == "pending"
    provider_refund_id = res.json["provider_refund_id"]
    send_webhook(
        client,
        {
            "id": "evt_refund_1",
            "type": "refund.updated",
            "refund_id": provider_refund_id,
            "amount": 700,
            "status": "succeeded",
        },
    )
    db.session.expire_all()
    assert db.session.execute(select(Refund)).scalar_one().status == "succeeded"


def test_admin_cancel_of_paid_order_refunds_in_full(client, paid_order):
    res = client.post(
        f"/api/v1/admin/orders/{paid_order['order_id']}/cancel",
        headers=paid_order["staff_headers"],
        json={"reason": "Fraud check failed"},
    )
    assert res.status_code == 200
    order = _order(paid_order["order_id"])
    assert order.status == "refunded" and order.refunded_total == order.grand_total
    assert db.session.get(InventoryItem, paid_order["variant_id"]).on_hand == 5


def test_order_keeps_snapshot_after_catalog_changes(client, paid_order):
    variant = paid_order["product"].variants[0]
    variant.price = 99999
    paid_order["product"].name = "Renamed"
    db.session.commit()
    mine = client.get(f"/api/v1/orders/{paid_order['number']}", headers=paid_order["headers"]).json
    assert mine["items"][0]["unit_price"] == 2000
    assert mine["items"][0]["product_name"] == "Trail Runner"


def test_order_list_is_scoped_to_customer(client, paid_order, factory):
    mine = client.get("/api/v1/orders", headers=paid_order["headers"]).json
    assert mine["total"] == 1
    other = client.get("/api/v1/orders", headers=factory.headers(factory.user())).json
    assert other["total"] == 0


def test_admin_order_search(client, paid_order):
    staff = paid_order["staff_headers"]
    res = client.get(f"/api/v1/admin/orders?q={paid_order['number']}", headers=staff)
    assert res.json["total"] == 1
    res = client.get("/api/v1/admin/orders?status=shipped", headers=staff)
    assert res.json["total"] == 0


def test_admin_payment_view(client, paid_order):
    res = client.get(
        f"/api/v1/admin/orders/{paid_order['order_id']}/payments",
        headers=paid_order["staff_headers"],
    )
    assert res.status_code == 200
    assert res.json["payments"][0]["status"] == "succeeded"
    assert res.json["events"][0]["outcome"] == "paid"
