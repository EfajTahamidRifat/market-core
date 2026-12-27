"""Server-rendered storefront and admin pages: rendering, sessions, CSRF and main flows."""

from __future__ import annotations

import re

import pytest

from app.extensions import db
from app.modules.orders.models import Order
from tests.factories import DEFAULT_PASSWORD


def csrf(client, path: str) -> str:
    html = client.get(path).get_data(as_text=True)
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match, f"no CSRF field on {path}"
    return match.group(1)


def sign_in(client, user, password: str = DEFAULT_PASSWORD):
    token = csrf(client, "/login")
    return client.post(
        "/login", data={"csrf_token": token, "email": user.email, "password": password}
    )


@pytest.fixture
def catalog(factory):
    category = factory.category("Knitwear")
    product = factory.product(name="Merino Crewneck", price=12800, category=category)
    factory.shipping_method()
    return product


def test_storefront_pages_render(client, catalog):
    paths = ["/", "/shop", f"/shop/{catalog.category.slug}", f"/products/{catalog.slug}"]
    for path in [*paths, "/bag", "/login"]:
        resp = client.get(path)
        assert resp.status_code == 200, path
        assert "text/html" in resp.content_type
    page = client.get(f"/products/{catalog.slug}").get_data(as_text=True)
    assert "Merino Crewneck" in page
    assert 'id="variant-data"' in page


def test_html_responses_carry_strict_csp(client, catalog):
    resp = client.get("/")
    policy = resp.headers["Content-Security-Policy"]
    assert "script-src 'self' https://js.stripe.com" in policy
    assert "'unsafe-inline'" not in policy
    assert "frame-ancestors 'none'" in policy
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    body = resp.get_data(as_text=True)
    # Only JSON data islands and external scripts; no inline script or style attributes.
    for tag in re.findall(r"<script[^>]*>", body):
        assert "src=" in tag or 'type="application/json"' in tag, tag
    assert 'style="' not in body


def test_unknown_page_renders_html_error(client):
    resp = client.get("/no-such-page")
    assert resp.status_code == 404
    assert "text/html" in resp.content_type
    assert "Back to the shop" in resp.get_data(as_text=True)


def test_api_errors_stay_json(client):
    resp = client.get("/api/v1/products/999999")
    assert resp.status_code == 404
    assert resp.is_json


def test_post_without_csrf_token_is_rejected(client, catalog):
    variant = catalog.variants[0]
    resp = client.post("/bag/add", data={"variant_id": variant.id})
    assert resp.status_code == 400


def test_register_sign_in_and_out(client, ctx):
    token = csrf(client, "/register")
    resp = client.post(
        "/register",
        data={
            "csrf_token": token,
            "full_name": "Ada Buyer",
            "email": "ada@example.com",
            "password": "a long enough passphrase",
        },
    )
    assert resp.status_code == 302 and resp.location.endswith("/account")
    assert "Hello, Ada" in client.get("/account").get_data(as_text=True)
    token = csrf(client, "/account")
    client.post("/logout", data={"csrf_token": token})
    assert client.get("/account").status_code == 302


def test_bad_login_shows_error(client, factory):
    user = factory.user()
    resp = sign_in(client, user, password="wrong password here")
    assert resp.status_code == 422
    assert "notice--error" in resp.get_data(as_text=True)


def test_register_shows_friendly_field_errors(client, ctx):
    token = csrf(client, "/register")
    resp = client.post(
        "/register", data={"csrf_token": token, "full_name": "", "email": "nope", "password": "x"}
    )
    html = resp.get_data(as_text=True)
    assert resp.status_code == 422
    assert "Enter a valid email address." in html
    assert "This field is required." in html


def test_login_ignores_offsite_next(client, factory):
    user = factory.user()
    token = csrf(client, "/login")
    resp = client.post(
        "/login",
        data={
            "csrf_token": token,
            "email": user.email,
            "password": DEFAULT_PASSWORD,
            "next": "https://evil.example/steal",
        },
    )
    assert resp.status_code == 302
    assert resp.location.startswith("/")
    assert "evil.example" not in resp.location


def test_admin_requires_staff(client, factory):
    assert client.get("/admin/").status_code == 302
    customer = factory.user()
    sign_in(client, customer)
    assert client.get("/admin/").status_code == 403


def test_admin_pages_render_for_admin(client, factory, catalog):
    admin = factory.user(roles=["admin"])
    sign_in(client, admin)
    for path in [
        "/admin/",
        "/admin/products",
        "/admin/products/new",
        f"/admin/products/{catalog.id}",
        "/admin/categories",
        "/admin/inventory",
        "/admin/orders",
        "/admin/refunds",
        "/admin/customers",
        "/admin/coupons",
        "/admin/shipping",
        "/admin/reviews",
        "/admin/audit",
        f"/admin/inventory/{catalog.variants[0].id}",
    ]:
        assert client.get(path).status_code == 200, path


def test_admin_creates_product_and_variant(client, factory, ctx):
    admin = factory.user(roles=["admin"])
    sign_in(client, admin)
    token = csrf(client, "/admin/products/new")
    resp = client.post("/admin/products/new", data={"csrf_token": token, "name": "Field Jacket"})
    assert resp.status_code == 302
    edit_url = resp.location
    token = csrf(client, edit_url)
    product_id = int(edit_url.rstrip("/").split("/")[-1])
    resp = client.post(
        f"/admin/products/{product_id}/variants",
        data={
            "csrf_token": token,
            "sku": "FJ-OLV-M",
            "size": "M",
            "color": "Olive",
            "price": "240.00",
            "initial_stock": "5",
        },
    )
    assert resp.status_code == 302
    page = client.get(edit_url).get_data(as_text=True)
    assert "FJ-OLV-M" in page
    assert "240.00" in page


def test_full_purchase_with_simulated_payment(client, factory, catalog):
    user = factory.user()
    factory.address(user)
    sign_in(client, user)
    variant = catalog.variants[0]

    token = csrf(client, f"/products/{catalog.slug}")
    resp = client.post("/bag/add", data={"csrf_token": token, "variant_id": variant.id})
    assert resp.status_code == 302
    bag = client.get("/bag").get_data(as_text=True)
    assert "Merino Crewneck" in bag

    page = client.get("/checkout").get_data(as_text=True)
    token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    key = re.search(r'name="idempotency_key" value="(\w+)"', page).group(1)
    total = re.search(r'name="expected_total" value="(\d+)"', page).group(1)
    resp = client.post(
        "/checkout",
        data={
            "csrf_token": token,
            "idempotency_key": key,
            "expected_total": total,
            "shipping_method": "standard",
            "action": "place",
        },
    )
    assert resp.status_code == 302 and "/checkout/pay/" in resp.location
    number = resp.location.rstrip("/").split("/")[-1]

    token = csrf(client, resp.location)
    resp = client.post(
        f"/checkout/pay/{number}/simulate", data={"csrf_token": token, "outcome": "succeeded"}
    )
    assert resp.status_code == 302
    done = client.get(resp.location).get_data(as_text=True)
    assert "Thank you" in done
    order = db.session.query(Order).filter_by(number=number).one()
    db.session.refresh(order)
    assert order.status == "paid"
    assert client.get(f"/orders/{number}/status.json").get_json() == {"status": "paid"}


def test_simulated_payment_is_off_in_production(app, client, factory, catalog):
    user = factory.user()
    sign_in(client, user)
    app.config["APP_ENV"] = "production"
    try:
        token = csrf(client, "/account")
        resp = client.post("/checkout/pay/MC-NOPE/simulate", data={"csrf_token": token})
        assert resp.status_code == 404
    finally:
        app.config["APP_ENV"] = "development"


def test_checkout_blocks_unverified_email(client, factory, catalog):
    user = factory.user(verified=False)
    factory.address(user)
    sign_in(client, user)
    token = csrf(client, f"/products/{catalog.slug}")
    client.post("/bag/add", data={"csrf_token": token, "variant_id": catalog.variants[0].id})
    page = client.get("/checkout").get_data(as_text=True)
    assert 'data-testid="verify-notice"' in page


def test_other_customers_orders_are_hidden(client, factory, catalog):
    owner = factory.user()
    order_user = factory.user()
    sign_in(client, owner)
    order = Order(
        number="MC-OTHER1",
        user_id=order_user.id,
        email=order_user.email,
        status="paid",
        currency="usd",
        subtotal=100,
        grand_total=100,
        shipping_method_code="standard",
        shipping_method_name="Standard",
        shipping_address={},
    )
    db.session.add(order)
    db.session.commit()
    assert client.get("/account/orders/MC-OTHER1").status_code == 404
    assert client.get("/checkout/complete/MC-OTHER1").status_code == 404


def test_session_cookie_flags(client, factory):
    user = factory.user()
    resp = sign_in(client, user)
    cookie = resp.headers.get("Set-Cookie", "")
    assert "HttpOnly" in cookie
    assert "SameSite=Lax" in cookie


@pytest.fixture
def page_cache(app):
    import redis

    client = redis.Redis.from_url(app.config["REDIS_URL"])

    def clear():
        for key in client.scan_iter("page:v1:*"):
            client.delete(key)

    clear()
    app.config["PAGE_CACHE_IN_TESTS"] = True
    yield client
    app.config["PAGE_CACHE_IN_TESTS"] = False
    clear()


def test_anonymous_pages_are_cached_with_personal_tokens(app, page_cache, catalog):
    first, second = app.test_client(), app.test_client()
    page_a = first.get(f"/products/{catalog.slug}").get_data(as_text=True)
    assert list(page_cache.scan_iter("page:v1:*")), "page was not cached"
    page_b = second.get(f"/products/{catalog.slug}").get_data(as_text=True)
    token_a = re.search(r'name="csrf_token" value="([^"]+)"', page_a).group(1)
    token_b = re.search(r'name="csrf_token" value="([^"]+)"', page_b).group(1)
    assert token_a != token_b
    assert "__mc_" not in page_a + page_b
    # The token from a cached page works for adding to the bag, and the count updates.
    resp = second.post(
        "/bag/add", data={"csrf_token": token_b, "variant_id": catalog.variants[0].id}
    )
    assert resp.status_code == 302
    again = second.get(f"/products/{catalog.slug}").get_data(as_text=True)
    assert 'data-testid="cart-count">1<' in again


def test_signed_in_pages_are_not_cached(client, page_cache, factory, catalog):
    sign_in(client, factory.user())
    html = client.get(f"/products/{catalog.slug}").get_data(as_text=True)
    assert "Save to wishlist" in html
    assert not list(page_cache.scan_iter("page:v1:*"))
