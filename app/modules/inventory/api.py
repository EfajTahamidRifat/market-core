"""Admin inventory endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from flask import Blueprint
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.common.api import endpoint
from app.common.pagination import Page, PageQuery, paginate
from app.extensions import db
from app.modules.audit import service as audit
from app.modules.catalog.models import Product, ProductVariant
from app.modules.catalog.service import get_variant
from app.modules.identity.auth import current_user
from app.modules.inventory import service
from app.modules.inventory.models import InventoryItem, InventoryMovement

bp = Blueprint("inventory", __name__, url_prefix="/api/v1/admin")
TAGS = ["Admin: Inventory"]


class StockOut(BaseModel):
    variant_id: int
    sku: str
    product_name: str
    on_hand: int
    reserved: int
    available: int
    low_stock_threshold: int


class AdjustIn(BaseModel):
    delta: int = Field(ge=-1_000_000, le=1_000_000)
    reason: Literal["adjustment", "restock"] = "adjustment"
    note: str = Field(default="", max_length=255)


class ThresholdIn(BaseModel):
    low_stock_threshold: int = Field(ge=0, le=100_000)


class StockQuery(PageQuery):
    low_stock: bool = False


class MovementOut(BaseModel):
    id: int
    delta_on_hand: int
    delta_reserved: int
    reason: str
    note: str
    order_id: int | None
    actor_id: int | None
    created_at: datetime


def _stock_out(item: InventoryItem, variant: ProductVariant, product: Product) -> StockOut:
    return StockOut(
        variant_id=variant.id,
        sku=variant.sku,
        product_name=product.name,
        on_hand=item.on_hand,
        reserved=item.reserved,
        available=item.available,
        low_stock_threshold=item.low_stock_threshold,
    )


def _stock_for(variant_id: int) -> StockOut:
    variant = get_variant(variant_id)
    item = service.get_item(variant_id)
    db.session.refresh(item)
    return _stock_out(item, variant, variant.product)


@bp.get("/inventory")
@endpoint(
    "List stock levels",
    tags=TAGS,
    query=StockQuery,
    response=Page[StockOut],
    auth="inventory:write",
)
def list_stock(query: StockQuery):
    stmt = (
        select(InventoryItem, ProductVariant, Product)
        .join(ProductVariant, ProductVariant.id == InventoryItem.variant_id)
        .join(Product, Product.id == ProductVariant.product_id)
        .order_by((InventoryItem.on_hand - InventoryItem.reserved).asc(), ProductVariant.id)
    )
    if query.low_stock:
        stmt = stmt.where(
            InventoryItem.on_hand - InventoryItem.reserved <= InventoryItem.low_stock_threshold
        )
    total = db.session.execute(select(db.func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.session.execute(
        stmt.limit(query.per_page).offset((query.page - 1) * query.per_page)
    ).all()
    return Page[StockOut](
        items=[_stock_out(i, v, p) for i, v, p in rows],
        page=query.page,
        per_page=query.per_page,
        total=total,
    )


@bp.post("/inventory/<int:variant_id>/adjust")
@endpoint(
    "Adjust stock on hand", tags=TAGS, body=AdjustIn, response=StockOut, auth="inventory:write"
)
def adjust(variant_id: int, body: AdjustIn):
    get_variant(variant_id)
    actor = current_user()
    new_on_hand = service.adjust(variant_id, body.delta, body.reason, body.note, actor.id)
    audit.record(
        "inventory.adjusted",
        "variant",
        variant_id,
        {"delta": body.delta, "on_hand": new_on_hand, "reason": body.reason},
    )
    db.session.commit()
    return _stock_for(variant_id)


@bp.put("/inventory/<int:variant_id>/threshold")
@endpoint(
    "Set the low-stock threshold",
    tags=TAGS,
    body=ThresholdIn,
    response=StockOut,
    auth="inventory:write",
)
def set_threshold(variant_id: int, body: ThresholdIn):
    get_variant(variant_id)
    item = service.ensure_item(variant_id)
    item.low_stock_threshold = body.low_stock_threshold
    db.session.commit()
    return _stock_for(variant_id)


@bp.get("/inventory/<int:variant_id>/movements")
@endpoint(
    "Stock movement history",
    tags=TAGS,
    query=PageQuery,
    response=Page[MovementOut],
    auth="inventory:write",
)
def movements(variant_id: int, query: PageQuery):
    stmt = (
        select(InventoryMovement)
        .where(InventoryMovement.variant_id == variant_id)
        .order_by(InventoryMovement.id.desc())
    )
    rows, total = paginate(stmt, query.page, query.per_page)
    return Page[MovementOut](
        items=[MovementOut.model_validate(m, from_attributes=True) for m in rows],
        page=query.page,
        per_page=query.per_page,
        total=total,
    )
