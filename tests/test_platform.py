"""Cross-cutting checks: access control on every admin route, OpenAPI coverage,
security headers, configuration safety, analytics and pure business rules."""

from __future__ import annotations

import re

import pytest

from app.common.money import apply_basis_points, format_amount
from app.config import ConfigError, Settings
from app.modules.orders.state import TRANSITIONS, can_transition, check_transition


def _concrete(rule: str) -> str:
    return re.sub(r"<(?:[a-z]+:)?[a-zA-Z_]+>", "1", rule)


def test_every_permission_route_refuses_customers_and_anonymous(app, client, factory):
    customer = factory.headers(factory.user())
    checked = 0
    for rule in app.url_map.iter_rules():
        meta = getattr(app.view_functions[rule.endpoint], "endpoint_meta", None)
        if meta is None or meta.auth in (None, "user"):
            continue
        for method in rule.methods - {"HEAD", "OPTIONS"}:
            path = _concrete(rule.rule)
            anon = client.open(path, method=method, json={})
            assert anon.status_code == 401, (method, path)
            res = client.open(path, method=method, json={}, headers=customer)
            assert res.status_code == 403, (method, path, res.status_code)
            checked += 1
    assert checked > 40


def test_every_user_route_requires_sign_in(app, client, ctx):
    for rule in app.url_map.iter_rules():
        meta = getattr(app.view_functions[rule.endpoint], "endpoint_meta", None)
        if meta is None or meta.auth != "user":
            continue
        for method in rule.methods - {"HEAD", "OPTIONS"}:
            res = client.open(_concrete(rule.rule), method=method, json={})
            assert res.status_code == 401, (method, rule.rule)


def test_openapi_documents_every_api_route(app, client, ctx):
    spec = client.get("/api/v1/openapi.json").json
    documented = {(path, method) for path, ops in spec["paths"].items() for method in ops}
    for rule in app.url_map.iter_rules():
        if not rule.rule.startswith("/api/v1/") or rule.rule == "/api/v1/openapi.json":
            continue
        path = re.sub(r"<(?:[a-z]+:)?([a-zA-Z_]+)>", r"{\1}", rule.rule)
        for method in rule.methods - {"HEAD", "OPTIONS"}:
            assert (path, method.lower()) in documented, (method, path)
    assert spec["paths"]["/api/v1/admin/orders"]["get"]["x-required-permission"] == "orders:read"


def test_security_headers(client, ctx):
    res = client.get("/healthz")
    assert res.headers["X-Content-Type-Options"] == "nosniff"
    assert res.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'none'" in res.headers["Content-Security-Policy"]
    assert res.headers["X-Request-ID"]


def test_request_id_is_sanitised(client, ctx):
    res = client.get("/healthz", headers={"X-Request-ID": "<script>injected</script>"})
    assert "injected" not in res.headers["X-Request-ID"]
    good = client.get("/healthz", headers={"X-Request-ID": "abcdef1234567890"})
    assert good.headers["X-Request-ID"] == "abcdef1234567890"


def test_errors_do_not_leak_internals(client, ctx):
    res = client.get("/api/v1/does-not-exist")
    assert res.status_code == 404
    assert set(res.json["error"]) == {"code", "message", "details"}


def test_readiness_reports_dependencies(client, ctx):
    res = client.get("/readyz")
    assert res.json["checks"]["database"] == "ok"


def test_metrics_endpoint(client, ctx):
    client.get("/healthz")
    assert b"http_requests_total" in client.get("/metrics").data


@pytest.mark.parametrize(
    "override,message",
    [
        ({"SECRET_KEY": "short"}, "SECRET_KEY"),
        ({"PAYMENT_PROVIDER": "fake"}, "PAYMENT_PROVIDER"),
        ({"STRIPE_SECRET_KEY": ""}, "Stripe"),
        ({"PUBLIC_BASE_URL": "http://shop.example.com"}, "https"),
        ({"RATELIMIT_STORAGE_URI": "memory://"}, "Redis"),
    ],
)
def test_production_refuses_unsafe_settings(override, message):
    base = {
        "APP_ENV": "production",
        "SECRET_KEY": "x" * 40,
        "PAYMENT_PROVIDER": "stripe",
        "STRIPE_SECRET_KEY": "sk_test_123",
        "STRIPE_WEBHOOK_SECRET": "whsec_123",
        "STRIPE_PUBLISHABLE_KEY": "pk_test_123",
        "PUBLIC_BASE_URL": "https://shop.example.com",
        "RATELIMIT_STORAGE_URI": "redis://r:6379/1",
    }
    Settings.from_env(base)  # valid baseline
    with pytest.raises(ConfigError, match=message):
        Settings.from_env({**base, **override})


def test_money_rounding_is_integer_half_up():
    assert apply_basis_points(1000, 750) == 75
    assert apply_basis_points(5, 1000) == 1  # 0.5 rounds up
    assert apply_basis_points(4, 1000) == 0
    with pytest.raises(ValueError):
        apply_basis_points(-1, 100)
    assert format_amount(123456, "usd") == "1234.56 USD"
    assert format_amount(500, "jpy") == "500 JPY"


def test_state_machine_has_no_way_out_of_terminal_states():
    for status in ("cancelled", "refunded"):
        assert TRANSITIONS[status] == set()
    assert not can_transition("delivered", "paid")
    assert can_transition("cancelled", "paid", system=True)
    assert not can_transition("cancelled", "paid")
    with pytest.raises(Exception, match="cannot move"):
        check_transition("pending", "shipped")


def test_discount_rules(ctx, factory):
    from app.modules.promotions.service import compute_discount

    pct = factory.coupon("P", kind="percent", value=50, max_discount=1000)
    assert compute_discount(pct, 5000).amount == 1000
    fixed = factory.coupon("F", kind="fixed", value=9999)
    assert compute_discount(fixed, 500).amount == 500  # never above the subtotal


def test_expired_and_future_coupons(client, factory):
    from datetime import timedelta

    from app.common.time import utcnow

    factory.coupon("OLD", ends_at=utcnow() - timedelta(days=1))
    factory.coupon("SOON", starts_at=utcnow() + timedelta(days=1))
    factory.coupon("MIN", min_subtotal=10000)
    for code in ("OLD", "SOON", "MIN", "NOPE"):
        res = client.post("/api/v1/coupons/check", json={"code": code, "subtotal": 5000})
        assert res.status_code == 422, code
    factory.coupon("GOOD", kind="fixed", value=700)
    ok = client.post("/api/v1/coupons/check", json={"code": "good", "subtotal": 5000})
    assert ok.json == {"code": "GOOD", "discount": 700, "free_shipping": False}


def test_analytics_summary(client, factory):
    from app.common.time import utcnow
    from app.extensions import db
    from app.modules.orders.models import Order

    user = factory.user()
    for total in (1000, 3000):
        db.session.add(
            Order(
                number=f"MC-A{factory.seq()}",
                user_id=user.id,
                email=user.email,
                status="paid",
                currency="usd",
                subtotal=total,
                grand_total=total,
                shipping_method_code="s",
                shipping_method_name="S",
                shipping_address={},
                paid_at=utcnow(),
            )
        )
    db.session.commit()
    headers = factory.headers(factory.user(roles=["manager"]))
    data = client.get("/api/v1/admin/analytics/summary", headers=headers).json
    assert data["orders"] == 2 and data["gross_revenue"] == 4000
    assert data["average_order_value"] == 2000
    daily = client.get("/api/v1/admin/analytics/daily", headers=headers).json
    assert daily[0]["revenue"] == 4000
    bad = client.get(
        "/api/v1/admin/analytics/summary?start=2026-01-01T00:00:00Z&end=2025-01-01T00:00:00Z",
        headers=headers,
    )
    assert bad.status_code == 422


def test_audit_log_api(client, factory):
    admin = factory.user(roles=["admin"])
    headers = factory.headers(admin)
    client.post("/api/v1/admin/products", headers=headers, json={"name": "Logged"})
    res = client.get("/api/v1/admin/audit-logs?action=product.created", headers=headers).json
    assert res["total"] == 1 and res["items"][0]["actor_id"] == admin.id


def _count_queries(app, fn) -> int:
    from sqlalchemy import event

    from app.extensions import db

    count = 0

    def before(*args, **kwargs):
        nonlocal count
        count += 1

    engine = db.engine
    event.listen(engine, "before_cursor_execute", before)
    try:
        fn()
    finally:
        event.remove(engine, "before_cursor_execute", before)
    return count


def test_product_listing_has_no_n_plus_one(app, client, factory):
    for _ in range(3):
        factory.product()
    small = _count_queries(app, lambda: client.get("/api/v1/products"))
    for _ in range(12):
        factory.product()
    large = _count_queries(app, lambda: client.get("/api/v1/products"))
    assert large == small


def test_committed_openapi_file_is_up_to_date(app):
    import json
    from pathlib import Path

    from app.modules.docs.openapi import build_spec

    committed = json.loads((Path(__file__).parent.parent / "docs" / "openapi.json").read_text())
    assert committed == json.loads(json.dumps(build_spec(app))), (
        "Run `flask export-openapi` and commit docs/openapi.json"
    )
