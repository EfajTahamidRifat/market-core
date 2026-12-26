"""Admin management of shipping methods, tax rates, coupons and campaigns."""

from __future__ import annotations

from sqlalchemy import select

from app.extensions import db
from app.modules.audit.models import AuditLog


def test_shipping_method_crud(client, factory):
    admin = factory.headers(factory.user(roles=["manager"]))
    res = client.post(
        "/api/v1/admin/shipping-methods",
        headers=admin,
        json={
            "code": "express",
            "name": "Express",
            "base_rate": 1500,
            "countries": ["us", "ca"],
            "min_days": 1,
            "max_days": 2,
        },
    )
    assert res.status_code == 201 and res.json["countries"] == ["US", "CA"]
    dup = client.post(
        "/api/v1/admin/shipping-methods",
        headers=admin,
        json={"code": "express", "name": "Again", "base_rate": 1},
    )
    assert dup.status_code == 409
    upd = client.patch(
        f"/api/v1/admin/shipping-methods/{res.json['id']}",
        headers=admin,
        json={"base_rate": 1200, "free_over": 20000},
    )
    assert upd.json["base_rate"] == 1200 and upd.json["free_over"] == 20000
    bad = client.patch(
        f"/api/v1/admin/shipping-methods/{res.json['id']}",
        headers=admin,
        json={"min_days": 9, "max_days": 3},
    )
    assert bad.status_code == 422
    listing = client.get("/api/v1/admin/shipping-methods", headers=admin).json
    assert [m["code"] for m in listing] == ["express"]
    bad_country = client.post(
        "/api/v1/admin/shipping-methods",
        headers=admin,
        json={"code": "x", "name": "X", "base_rate": 1, "countries": ["USA"]},
    )
    assert bad_country.status_code == 422


def test_tax_rate_upsert_and_delete(client, factory):
    admin = factory.headers(factory.user(roles=["manager"]))
    body = {"country": "us", "region": "NY", "name": "NY tax", "rate_bp": 800}
    first = client.put("/api/v1/admin/tax-rates", headers=admin, json=body).json
    second = client.put(
        "/api/v1/admin/tax-rates", headers=admin, json={**body, "rate_bp": 875}
    ).json
    assert first["id"] == second["id"] and second["rate_bp"] == 875
    assert (
        client.put(
            "/api/v1/admin/tax-rates", headers=admin, json={**body, "rate_bp": 20000}
        ).status_code
        == 422
    )
    assert len(client.get("/api/v1/admin/tax-rates", headers=admin).json) == 1
    assert client.delete(f"/api/v1/admin/tax-rates/{first['id']}", headers=admin).status_code == 204
    assert client.get("/api/v1/admin/tax-rates", headers=admin).json == []


def test_coupon_and_campaign_management(client, factory):
    admin = factory.headers(factory.user(roles=["catalog_manager"]))
    campaign = client.post(
        "/api/v1/admin/campaigns", headers=admin, json={"name": "Winter sale"}
    ).json
    res = client.post(
        "/api/v1/admin/coupons",
        headers=admin,
        json={
            "code": "winter20",
            "kind": "percent",
            "value": 20,
            "campaign_id": campaign["id"],
            "usage_limit": 100,
        },
    )
    assert res.status_code == 201 and res.json["code"] == "WINTER20"
    assert (
        client.post(
            "/api/v1/admin/coupons",
            headers=admin,
            json={"code": "WINTER20", "kind": "fixed", "value": 5},
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/api/v1/admin/coupons",
            headers=admin,
            json={"code": "BAD", "kind": "percent", "value": 150},
        ).status_code
        == 422
    )
    upd = client.patch(
        f"/api/v1/admin/coupons/{res.json['id']}", headers=admin, json={"is_active": False}
    )
    assert upd.json["is_active"] is False
    check = client.post("/api/v1/coupons/check", json={"code": "WINTER20", "subtotal": 1000})
    assert check.status_code == 422
    client.patch(f"/api/v1/admin/coupons/{res.json['id']}", headers=admin, json={"is_active": True})
    client.patch(
        f"/api/v1/admin/campaigns/{campaign['id']}", headers=admin, json={"is_active": False}
    )
    stopped = client.post("/api/v1/coupons/check", json={"code": "WINTER20", "subtotal": 1000})
    assert stopped.status_code == 422  # campaign switched off
    assert client.get("/api/v1/admin/coupons", headers=admin).json["total"] == 1
    assert len(client.get("/api/v1/admin/campaigns", headers=admin).json) == 1
    actions = {a.action for a in db.session.execute(select(AuditLog)).scalars()}
    assert {"coupon.created", "coupon.updated", "campaign.created", "campaign.updated"} <= actions
