"""Catalog endpoints: public browsing and admin management."""

from __future__ import annotations

from flask import Blueprint, current_app, request, send_from_directory
from sqlalchemy import func, select
from werkzeug.exceptions import NotFound as HttpNotFound

from app.common.api import endpoint
from app.common.errors import NotFound
from app.common.pagination import Page, paginate
from app.extensions import db, limiter
from app.modules.catalog import images as image_service
from app.modules.catalog import queries, service
from app.modules.catalog.models import Category, Product, ProductImage, ProductVariant
from app.modules.catalog.schemas import (
    AdminProductQuery,
    CategoryIn,
    CategoryNode,
    CategoryOut,
    CategoryRef,
    CategoryUpdate,
    ImageOut,
    ProductAdminOut,
    ProductIn,
    ProductListItem,
    ProductOut,
    ProductQuery,
    ProductUpdate,
    RatingSummary,
    VariantAdminOut,
    VariantIn,
    VariantOut,
    VariantUpdate,
)
from app.modules.inventory.models import InventoryItem
from app.modules.inventory.service import available_map
from app.modules.pricing.service import sale_active, unit_price
from app.modules.reviews.service import rating_summaries

bp = Blueprint("catalog", __name__)
TAGS = ["Catalog"]
ADMIN_TAGS = ["Admin: Catalog"]


# --- serializers -----------------------------------------------------------


def _image_out(img: ProductImage) -> ImageOut:
    return ImageOut(
        id=img.id,
        url=image_service.public_url(img),
        alt_text=img.alt_text,
        width=img.width,
        height=img.height,
        variant_id=img.variant_id,
        position=img.position,
    )


def _variant_out(v: ProductVariant, available: int) -> VariantOut:
    return VariantOut(
        id=v.id,
        sku=v.sku,
        name=v.name,
        options=v.options,
        price=v.price,
        unit_price=unit_price(v),
        compare_at_price=v.compare_at_price,
        on_sale=sale_active(v),
        in_stock=available > 0,
    )


def _rating(summaries: dict, product_id: int) -> RatingSummary:
    avg, count = summaries.get(product_id, (None, 0))
    return RatingSummary(average=avg, count=count)


def _product_out(p: Product) -> ProductOut:
    variants = [v for v in p.variants if v.is_active]
    stock = available_map([v.id for v in variants])
    return ProductOut(
        id=p.id,
        slug=p.slug,
        name=p.name,
        description=p.description,
        brand=p.brand,
        category=CategoryRef(id=p.category.id, name=p.category.name, slug=p.category.slug)
        if p.category
        else None,
        currency=current_app.config["STORE_CURRENCY"],
        variants=[_variant_out(v, stock[v.id]) for v in variants],
        images=[_image_out(i) for i in p.images],
        rating=_rating(rating_summaries([p.id]), p.id),
    )


def _product_admin_out(p: Product) -> ProductAdminOut:
    items = {
        i.variant_id: i
        for i in db.session.execute(
            select(InventoryItem).where(InventoryItem.variant_id.in_([v.id for v in p.variants]))
        ).scalars()
    }
    variants = []
    for v in p.variants:
        item = items.get(v.id)
        on_hand, reserved = (item.on_hand, item.reserved) if item else (0, 0)
        base = _variant_out(v, on_hand - reserved).model_dump()
        variants.append(
            VariantAdminOut(
                **base,
                sale_price=v.sale_price,
                sale_starts_at=v.sale_starts_at,
                sale_ends_at=v.sale_ends_at,
                weight_grams=v.weight_grams,
                is_active=v.is_active,
                on_hand=on_hand,
                reserved=reserved,
            )
        )
    return ProductAdminOut(
        id=p.id,
        slug=p.slug,
        name=p.name,
        description=p.description,
        brand=p.brand,
        status=p.status,
        category_id=p.category_id,
        variants=variants,
        images=[_image_out(i) for i in p.images],
        created_at=p.created_at,
        updated_at=p.updated_at,
    )


# --- public ----------------------------------------------------------------


@bp.get("/api/v1/categories")
@endpoint("Category tree", tags=TAGS, response=list[CategoryNode])
def category_tree():
    return service.category_tree()


@bp.get("/api/v1/products")
@endpoint(
    "Search, filter and sort products",
    tags=TAGS,
    query=ProductQuery,
    response=Page[ProductListItem],
)
def list_products(query: ProductQuery):
    products, total = paginate(queries.filtered_products(query), query.page, query.per_page)
    items = [
        ProductListItem(
            id=c.product.id,
            slug=c.product.slug,
            name=c.product.name,
            brand=c.product.brand,
            price_from=c.price_from,
            in_stock=c.in_stock,
            image=_image_out(c.images[0]) if c.images else None,
            rating=RatingSummary(average=c.rating[0], count=c.rating[1]),
        )
        for c in queries.product_cards(products)
    ]
    return Page[ProductListItem](items=items, page=query.page, per_page=query.per_page, total=total)


@bp.get("/api/v1/products/<slug>")
@endpoint("Get a product with its variants and images", tags=TAGS, response=ProductOut)
def get_product(slug: str):
    return _product_out(service.get_active_product_by_slug(slug))


@bp.get("/media/products/<path:file_name>")
@limiter.exempt
def media(file_name: str):
    """Development helper. In production Nginx serves /media directly."""
    try:
        return send_from_directory(image_service.upload_dir(), file_name, max_age=86400)
    except HttpNotFound as exc:
        raise NotFound("File not found") from exc


# --- admin -----------------------------------------------------------------


@bp.get("/api/v1/admin/categories")
@endpoint("List all categories", tags=ADMIN_TAGS, response=list[CategoryOut], auth="catalog:write")
def admin_list_categories():
    rows = db.session.execute(select(Category).order_by(Category.position, Category.name)).scalars()
    return [CategoryOut.model_validate(c).model_dump() for c in rows]


@bp.post("/api/v1/admin/categories")
@endpoint(
    "Create a category",
    tags=ADMIN_TAGS,
    body=CategoryIn,
    response=CategoryOut,
    status=201,
    auth="catalog:write",
)
def admin_create_category(body: CategoryIn):
    return CategoryOut.model_validate(service.create_category(body.model_dump()))


@bp.patch("/api/v1/admin/categories/<int:category_id>")
@endpoint(
    "Update a category",
    tags=ADMIN_TAGS,
    body=CategoryUpdate,
    response=CategoryOut,
    auth="catalog:write",
)
def admin_update_category(category_id: int, body: CategoryUpdate):
    return CategoryOut.model_validate(
        service.update_category(category_id, body.model_dump(exclude_unset=True))
    )


@bp.delete("/api/v1/admin/categories/<int:category_id>")
@endpoint("Delete an empty category", tags=ADMIN_TAGS, status=204, auth="catalog:write")
def admin_delete_category(category_id: int):
    service.delete_category(category_id)


@bp.get("/api/v1/admin/products")
@endpoint(
    "List products in any status",
    tags=ADMIN_TAGS,
    query=AdminProductQuery,
    response=Page[ProductAdminOut],
    auth="catalog:write",
)
def admin_list_products(query: AdminProductQuery):
    stmt = select(Product).order_by(Product.id.desc())
    if query.status:
        stmt = stmt.where(Product.status == query.status)
    if query.q:
        stmt = stmt.where(
            Product.search_vector.op("@@")(func.websearch_to_tsquery("simple", query.q))
        )
    rows, total = paginate(stmt, query.page, query.per_page)
    return Page[ProductAdminOut](
        items=[_product_admin_out(p) for p in rows],
        page=query.page,
        per_page=query.per_page,
        total=total,
    )


@bp.post("/api/v1/admin/products")
@endpoint(
    "Create a product",
    tags=ADMIN_TAGS,
    body=ProductIn,
    response=ProductAdminOut,
    status=201,
    auth="catalog:write",
)
def admin_create_product(body: ProductIn):
    data = body.model_dump()
    data["status"] = "draft"  # publish after adding a variant
    return _product_admin_out(service.create_product(data))


@bp.get("/api/v1/admin/products/<int:product_id>")
@endpoint("Get a product", tags=ADMIN_TAGS, response=ProductAdminOut, auth="catalog:write")
def admin_get_product(product_id: int):
    return _product_admin_out(service.get_product(product_id))


@bp.patch("/api/v1/admin/products/<int:product_id>")
@endpoint(
    "Update or publish a product",
    tags=ADMIN_TAGS,
    body=ProductUpdate,
    response=ProductAdminOut,
    auth="catalog:write",
)
def admin_update_product(product_id: int, body: ProductUpdate):
    return _product_admin_out(
        service.update_product(product_id, body.model_dump(exclude_unset=True))
    )


@bp.post("/api/v1/admin/products/<int:product_id>/variants")
@endpoint(
    "Add a variant",
    tags=ADMIN_TAGS,
    body=VariantIn,
    response=ProductAdminOut,
    status=201,
    auth="catalog:write",
)
def admin_create_variant(product_id: int, body: VariantIn):
    service.create_variant(product_id, body.model_dump())
    return _product_admin_out(service.get_product(product_id))


@bp.patch("/api/v1/admin/variants/<int:variant_id>")
@endpoint(
    "Update a variant's price, sale or options",
    tags=ADMIN_TAGS,
    body=VariantUpdate,
    response=ProductAdminOut,
    auth="catalog:write",
)
def admin_update_variant(variant_id: int, body: VariantUpdate):
    variant = service.update_variant(variant_id, body.model_dump(exclude_unset=True))
    return _product_admin_out(service.get_product(variant.product_id))


@bp.post("/api/v1/admin/products/<int:product_id>/images")
@limiter.limit("60 per hour")
@endpoint(
    "Upload a product image (multipart field 'file')",
    tags=ADMIN_TAGS,
    response=ImageOut,
    status=201,
    auth="catalog:write",
    multipart={"file": "binary", "alt_text": "string", "variant_id": "integer"},
)
def admin_upload_image(product_id: int):
    variant_raw = request.form.get("variant_id")
    try:
        variant_id = int(variant_raw) if variant_raw else None
    except ValueError:
        variant_id = -1
    image = image_service.save_upload(
        product_id, request.files.get("file"), request.form.get("alt_text", ""), variant_id
    )
    return _image_out(image)


@bp.delete("/api/v1/admin/images/<int:image_id>")
@endpoint("Delete a product image", tags=ADMIN_TAGS, status=204, auth="catalog:write")
def admin_delete_image(image_id: int):
    image_service.delete_image(image_id)
