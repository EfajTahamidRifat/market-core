"""Cart behaviour and the customer address book."""

from __future__ import annotations

from sqlalchemy import select

from app.extensions import db
from app.modules.cart.models import Cart


def test_guest_cart_gets_token_and_uses_server_prices(client, factory):
    p = factory.product(price=1234)
    res = client.post(
        "/api/v1/cart/items", json={"variant_id": p.variants[0].id, "quantity": 2, "unit_price": 1}
    )
    assert res.status_code == 200
    token = res.json["guest_token"]
    assert token and res.json["subtotal"] == 2468
    again = client.get("/api/v1/cart", headers={"X-Cart-Token": token}).json
    assert again["items"][0]["quantity"] == 2 and again["guest_token"] is None
    assert db.session.execute(select(Cart)).scalar_one().guest_token_hash != token


def test_guest_token_cannot_open_customer_cart(client, factory):
    user = factory.user()
    p = factory.product()
    client.post(
        "/api/v1/cart/items", json={"variant_id": p.variants[0].id}, headers=factory.headers(user)
    )
    res = client.get("/api/v1/cart", headers={"X-Cart-Token": "made-up-token-value"})
    assert res.json["items"] == []


def test_update_and_remove_items(client, factory):
    headers = factory.headers(factory.user())
    p = factory.product()
    vid = p.variants[0].id
    client.post("/api/v1/cart/items", json={"variant_id": vid, "quantity": 1}, headers=headers)
    client.post("/api/v1/cart/items", json={"variant_id": vid, "quantity": 2}, headers=headers)
    assert client.get("/api/v1/cart", headers=headers).json["items"][0]["quantity"] == 3
    client.put(f"/api/v1/cart/items/{vid}", json={"quantity": 1}, headers=headers)
    assert client.get("/api/v1/cart", headers=headers).json["items"][0]["quantity"] == 1
    client.delete(f"/api/v1/cart/items/{vid}", headers=headers)
    assert client.get("/api/v1/cart", headers=headers).json["items"] == []


def test_quantity_limits(client, factory):
    p = factory.product()
    res = client.post("/api/v1/cart/items", json={"variant_id": p.variants[0].id, "quantity": 0})
    assert res.status_code == 422
    res = client.post("/api/v1/cart/items", json={"variant_id": p.variants[0].id, "quantity": 500})
    assert res.status_code == 422


def test_unavailable_products_cannot_be_added(client, factory):
    draft = factory.product(status="draft")
    res = client.post("/api/v1/cart/items", json={"variant_id": draft.variants[0].id})
    assert res.status_code == 404
    res = client.post("/api/v1/cart/items", json={"variant_id": 999999})
    assert res.status_code == 404


def test_cart_flags_items_that_went_out_of_stock(client, factory):
    headers = factory.headers(factory.user())
    p = factory.product(stock=5)
    client.post(
        "/api/v1/cart/items", json={"variant_id": p.variants[0].id, "quantity": 3}, headers=headers
    )
    from app.modules.inventory.models import InventoryItem

    db.session.get(InventoryItem, p.variants[0].id).on_hand = 1
    db.session.commit()
    cart = client.get("/api/v1/cart", headers=headers).json
    assert cart["problems"] == [
        {"variant_id": p.variants[0].id, "problem": "insufficient_stock", "available": 1}
    ]


def test_merge_guest_cart_after_login(client, factory):
    user = factory.user()
    headers = factory.headers(user)
    p1, p2 = factory.product(), factory.product()
    client.post("/api/v1/cart/items", json={"variant_id": p1.variants[0].id}, headers=headers)
    guest = client.post("/api/v1/cart/items", json={"variant_id": p1.variants[0].id, "quantity": 2})
    token = guest.json["guest_token"]
    client.post(
        "/api/v1/cart/items",
        json={"variant_id": p2.variants[0].id},
        headers={"X-Cart-Token": token},
    )
    merged = client.post("/api/v1/cart/merge", headers={**headers, "X-Cart-Token": token}).json
    quantities = {i["variant_id"]: i["quantity"] for i in merged["items"]}
    assert quantities == {p1.variants[0].id: 3, p2.variants[0].id: 1}
    assert client.get("/api/v1/cart", headers={"X-Cart-Token": token}).json["items"] == []


def test_quote_with_shipping_tax_and_coupon(client, factory):
    factory.shipping_method("standard", base_rate=700, free_over=10000)
    factory.tax_rate("US", region="", rate_bp=500)
    factory.tax_rate("US", region="NY", rate_bp=800, applies_to_shipping=True)
    factory.coupon("TENOFF", kind="fixed", value=1000)
    p = factory.product(price=4000)
    res = client.post("/api/v1/cart/items", json={"variant_id": p.variants[0].id, "quantity": 2})
    token = res.json["guest_token"]
    q = client.post(
        "/api/v1/cart/quote",
        headers={"X-Cart-Token": token},
        json={
            "country": "us",
            "region": "NY",
            "shipping_method": "standard",
            "coupon_code": "tenoff",
        },
    ).json
    assert q["subtotal"] == 8000 and q["discount"] == 1000 and q["shipping"] == 700
    assert q["tax"] == 616  # 8% of (7000 + 700)
    assert q["total"] == 8000 - 1000 + 700 + 616


def test_shipping_methods_by_country(client, factory):
    factory.shipping_method("domestic", countries=["US"])
    factory.shipping_method("worldwide")
    us = {m["code"] for m in client.get("/api/v1/shipping-methods?country=US").json}
    bd = {m["code"] for m in client.get("/api/v1/shipping-methods?country=BD").json}
    assert us == {"domestic", "worldwide"} and bd == {"worldwide"}


def test_address_book_is_private(client, factory):
    alice, bob = factory.user(), factory.user()
    ha, hb = factory.headers(alice), factory.headers(bob)
    body = {"full_name": "Alice", "line1": "1 Road", "city": "Dhaka", "country": "bd"}
    created = client.post("/api/v1/me/addresses", json=body, headers=ha).json
    assert created["country"] == "BD" and created["is_default"] is True
    assert client.get("/api/v1/me/addresses", headers=hb).json == []
    assert (
        client.patch(
            f"/api/v1/me/addresses/{created['id']}", json={"city": "X"}, headers=hb
        ).status_code
        == 404
    )
    assert client.delete(f"/api/v1/me/addresses/{created['id']}", headers=hb).status_code == 404


def test_only_one_default_address(client, factory):
    headers = factory.headers(factory.user())
    body = {"full_name": "A", "line1": "1", "city": "C", "country": "US"}
    first = client.post("/api/v1/me/addresses", json=body, headers=headers).json
    second = client.post(
        "/api/v1/me/addresses", json={**body, "is_default": True}, headers=headers
    ).json
    listing = client.get("/api/v1/me/addresses", headers=headers).json
    defaults = [a["id"] for a in listing if a["is_default"]]
    assert defaults == [second["id"]] and first["id"] != second["id"]


def test_profile_update(client, factory):
    headers = factory.headers(factory.user())
    res = client.patch(
        "/api/v1/me/profile", json={"full_name": "New Name", "phone": "+880 1700"}, headers=headers
    )
    assert res.json["full_name"] == "New Name" and res.json["phone"] == "+880 1700"
    bad = client.patch("/api/v1/me/profile", json={"phone": "<script>"}, headers=headers)
    assert bad.status_code == 422


def test_admin_can_disable_customer(client, factory):
    admin = factory.headers(factory.user(roles=["manager"]))
    customer = factory.user()
    customer_headers = factory.headers(customer)
    res = client.post(f"/api/v1/admin/customers/{customer.id}/disable", headers=admin)
    assert res.status_code == 200 and res.json["is_active"] is False
    assert client.get("/api/v1/me", headers=customer_headers).status_code == 401
    found = client.get(f"/api/v1/admin/customers?q={customer.email}", headers=admin).json
    assert found["total"] == 1
