"""Catalog administration, public browsing, images and stock control."""

from __future__ import annotations

import io

import pytest
from PIL import Image
from sqlalchemy import select

from app.extensions import db
from app.modules.audit.models import AuditLog
from app.modules.inventory import service as inventory
from app.modules.inventory.models import InventoryItem, InventoryMovement


@pytest.fixture
def admin(factory):
    return factory.headers(factory.user(roles=["catalog_manager"]))


def _create_product(client, admin, **kw):
    res = client.post(
        "/api/v1/admin/products", headers=admin, json={"name": kw.pop("name", "Rain Jacket"), **kw}
    )
    assert res.status_code == 201, res.json
    return res.json


def test_create_product_variant_and_publish(client, admin):
    product = _create_product(client, admin, status="active")
    assert product["status"] == "draft"  # always created as draft
    res = client.patch(
        f"/api/v1/admin/products/{product['id']}", headers=admin, json={"status": "active"}
    )
    assert res.status_code == 422 and res.json["error"]["code"] == "no_active_variant"
    res = client.post(
        f"/api/v1/admin/products/{product['id']}/variants",
        headers=admin,
        json={"sku": "RJ-M", "price": 8900, "options": {"size": "M"}},
    )
    assert res.status_code == 201
    res = client.patch(
        f"/api/v1/admin/products/{product['id']}", headers=admin, json={"status": "active"}
    )
    assert res.status_code == 200
    public = client.get(f"/api/v1/products/{product['slug']}")
    assert public.status_code == 200
    assert public.json["variants"][0]["unit_price"] == 8900
    assert public.json["variants"][0]["in_stock"] is False


def test_duplicate_sku_is_conflict(client, admin):
    p = _create_product(client, admin)
    client.post(
        f"/api/v1/admin/products/{p['id']}/variants",
        headers=admin,
        json={"sku": "DUP-1", "price": 100},
    )
    res = client.post(
        f"/api/v1/admin/products/{p['id']}/variants",
        headers=admin,
        json={"sku": "DUP-1", "price": 100},
    )
    assert res.status_code == 409


def test_variant_price_rules(client, admin):
    p = _create_product(client, admin)
    res = client.post(
        f"/api/v1/admin/products/{p['id']}/variants",
        headers=admin,
        json={"sku": "BAD-1", "price": 1000, "sale_price": 1500},
    )
    assert res.status_code == 422
    res = client.post(
        f"/api/v1/admin/products/{p['id']}/variants",
        headers=admin,
        json={"sku": "NEG-1", "price": -1},
    )
    assert res.status_code == 422


def test_drafts_are_hidden_from_customers(client, factory):
    factory.product(name="Hidden thing", status="draft")
    assert client.get("/api/v1/products").json["total"] == 0
    p = factory.product(name="Visible", status="active")
    listing = client.get("/api/v1/products").json
    assert listing["total"] == 1 and listing["items"][0]["slug"] == p.slug


def test_search_filter_and_sort(client, factory):
    shoes = factory.category("Shoes")
    trail = factory.category("Trail", parent=shoes)
    factory.product(name="Mountain Boot", price=12000, category=trail, brand="Peak")
    factory.product(name="City Sneaker", price=6000, category=shoes, brand="Urban")
    factory.product(name="Wool Scarf", price=3000, brand="Knit")
    assert client.get("/api/v1/products?q=boot").json["items"][0]["name"] == "Mountain Boot"
    in_shoes = client.get(f"/api/v1/products?category={shoes.slug}").json
    assert in_shoes["total"] == 2  # includes the subcategory
    cheap = client.get("/api/v1/products?max_price=7000&sort=price_asc").json
    assert [i["name"] for i in cheap["items"]] == ["Wool Scarf", "City Sneaker"]
    desc = client.get("/api/v1/products?sort=price_desc").json
    assert desc["items"][0]["name"] == "Mountain Boot"
    assert client.get("/api/v1/products?brand=urban").json["total"] == 1


def test_sale_price_applies_only_inside_window(client, factory):
    from datetime import timedelta

    from app.common.time import utcnow

    p = factory.product(
        price=5000,
        sale_price=4000,
        sale_starts_at=utcnow() - timedelta(days=1),
        sale_ends_at=utcnow() + timedelta(days=1),
    )
    v = client.get(f"/api/v1/products/{p.slug}").json["variants"][0]
    assert v["unit_price"] == 4000 and v["on_sale"] is True
    q = factory.product(price=5000, sale_price=4000, sale_starts_at=utcnow() + timedelta(days=1))
    v = client.get(f"/api/v1/products/{q.slug}").json["variants"][0]
    assert v["unit_price"] == 5000 and v["on_sale"] is False


def test_invalid_query_parameters_are_rejected(client, ctx):
    assert client.get("/api/v1/products?per_page=1000").status_code == 422
    assert client.get("/api/v1/products?sort=drop_table").status_code == 422


def test_search_input_is_parameterized(client, factory):
    factory.product(name="Safe")
    res = client.get("/api/v1/products", query_string={"q": "'; DROP TABLE products; --"})
    assert res.status_code == 200
    assert client.get("/api/v1/products").json["total"] == 1


def test_category_cycle_is_refused(client, admin):
    a = client.post("/api/v1/admin/categories", headers=admin, json={"name": "A"}).json
    b = client.post(
        "/api/v1/admin/categories", headers=admin, json={"name": "B", "parent_id": a["id"]}
    ).json
    res = client.patch(
        f"/api/v1/admin/categories/{a['id']}", headers=admin, json={"parent_id": b["id"]}
    )
    assert res.status_code == 422 and res.json["error"]["code"] == "category_cycle"


def test_category_in_use_cannot_be_deleted(client, admin, factory):
    c = factory.category("Hats")
    factory.product(category=c)
    res = client.delete(f"/api/v1/admin/categories/{c.id}", headers=admin)
    assert res.status_code == 422


def test_category_tree(client, factory):
    root = factory.category("Clothing")
    factory.category("Jackets", parent=root)
    tree = client.get("/api/v1/categories").json
    assert tree[0]["name"] == "Clothing" and tree[0]["children"][0]["name"] == "Jackets"


def _png(width=10, height=10, fmt="PNG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), "red").save(buf, format=fmt)
    return buf.getvalue()


def test_image_upload_accepts_real_images(client, admin, factory, app):
    p = factory.product()
    res = client.post(
        f"/api/v1/admin/products/{p.id}/images",
        headers=admin,
        data={"file": (io.BytesIO(_png()), "photo.png"), "alt_text": "Red"},
        content_type="multipart/form-data",
    )
    assert res.status_code == 201, res.json
    assert res.json["url"].startswith("/media/products/") and res.json["url"].endswith(".png")
    assert "photo" not in res.json["url"]
    assert client.get(res.json["url"]).status_code == 200


def test_image_upload_rejects_non_images(client, admin, factory):
    p = factory.product()
    for payload, name in [
        (b"<?php system($_GET['c']); ?>", "shell.php"),
        (b"GIF89a" + b"\x00" * 20, "x.png"),
        (b"%PDF-1.4", "doc.png"),
    ]:
        res = client.post(
            f"/api/v1/admin/products/{p.id}/images",
            headers=admin,
            data={"file": (io.BytesIO(payload), name)},
            content_type="multipart/form-data",
        )
        assert res.status_code == 422, name


def test_image_upload_rejects_disallowed_format(client, admin, factory):
    p = factory.product()
    res = client.post(
        f"/api/v1/admin/products/{p.id}/images",
        headers=admin,
        data={"file": (io.BytesIO(_png(fmt="GIF")), "a.gif")},
        content_type="multipart/form-data",
    )
    assert res.status_code == 422


def test_image_upload_rejects_oversized_file(client, admin, factory, app, monkeypatch):
    p = factory.product()
    monkeypatch.setitem(app.config, "MAX_UPLOAD_BYTES", 100)
    res = client.post(
        f"/api/v1/admin/products/{p.id}/images",
        headers=admin,
        data={"file": (io.BytesIO(_png(200, 200)), "big.png")},
        content_type="multipart/form-data",
    )
    assert res.status_code == 422
    assert res.json["error"]["code"] == "image_too_large"


def test_media_path_traversal_is_blocked(client, ctx):
    assert client.get("/media/products/../../etc/passwd").status_code == 404


def test_customer_cannot_manage_catalog(client, factory):
    headers = factory.headers(factory.user())
    assert (
        client.post("/api/v1/admin/products", headers=headers, json={"name": "X"}).status_code
        == 403
    )


def test_catalog_changes_are_audited(client, admin):
    _create_product(client, admin, name="Audited")
    assert db.session.execute(
        select(AuditLog).where(AuditLog.action == "product.created")
    ).scalar_one()


def test_stock_adjustment_and_history(client, factory):
    staff = factory.headers(factory.user(roles=["catalog_manager"]))
    p = factory.product(stock=5)
    vid = p.variants[0].id
    res = client.post(
        f"/api/v1/admin/inventory/{vid}/adjust",
        headers=staff,
        json={"delta": 7, "reason": "restock", "note": "New delivery"},
    )
    assert res.status_code == 200 and res.json["on_hand"] == 12
    hist = client.get(f"/api/v1/admin/inventory/{vid}/movements", headers=staff).json
    assert hist["items"][0]["delta_on_hand"] == 7


def test_stock_cannot_drop_below_reserved(ctx, factory):
    from datetime import timedelta

    from app.common.time import utcnow

    p = factory.product(stock=5)
    vid = p.variants[0].id
    order = _dummy_order(factory)
    inventory.reserve(order, [(vid, 4)], utcnow() + timedelta(minutes=5))
    db.session.commit()
    with pytest.raises(Exception) as err:
        inventory.adjust(vid, -2, "adjustment")
    assert getattr(err.value, "code", "") == "below_reserved"


def _dummy_order(factory) -> int:
    from app.modules.orders.models import Order

    user = factory.user()
    order = Order(
        number=f"MC-T{factory.seq()}",
        user_id=user.id,
        email=user.email,
        currency="usd",
        subtotal=0,
        grand_total=0,
        shipping_method_code="x",
        shipping_method_name="x",
        shipping_address={},
    )
    db.session.add(order)
    db.session.commit()
    return order.id


def test_reserve_release_and_commit_keep_ledger_balanced(ctx, factory):
    from datetime import timedelta

    from app.common.time import utcnow

    p = factory.product(stock=10)
    vid = p.variants[0].id
    o1, o2 = _dummy_order(factory), _dummy_order(factory)
    inventory.reserve(o1, [(vid, 3)], utcnow() + timedelta(minutes=5))
    inventory.reserve(o2, [(vid, 2)], utcnow() + timedelta(minutes=5))
    db.session.commit()
    inventory.commit(o1)
    inventory.release(o2)
    inventory.release(o2)  # second call is a no-op
    db.session.commit()
    db.session.expire_all()
    item = db.session.get(InventoryItem, vid)
    assert (item.on_hand, item.reserved) == (7, 0)
    moves = (
        db.session.execute(select(InventoryMovement).where(InventoryMovement.variant_id == vid))
        .scalars()
        .all()
    )
    assert sum(m.delta_reserved for m in moves) == 0
    assert sum(m.delta_on_hand for m in moves) == -3


def test_low_stock_listing(client, factory):
    staff = factory.headers(factory.user(roles=["catalog_manager"]))
    factory.product(stock=1)
    factory.product(stock=50)
    res = client.get("/api/v1/admin/inventory?low_stock=true", headers=staff).json
    assert res["total"] == 1


def test_image_upload_never_parses_tiff(client, admin, factory):
    p = factory.product()
    res = client.post(
        f"/api/v1/admin/products/{p.id}/images",
        headers=admin,
        data={"file": (io.BytesIO(_png(fmt="TIFF")), "photo.png")},
        content_type="multipart/form-data",
    )
    assert res.status_code == 422
