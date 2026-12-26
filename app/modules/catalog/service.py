"""Catalog business logic."""

from __future__ import annotations

from typing import Any

from sqlalchemy import exists, func, select
from sqlalchemy.exc import IntegrityError

from app.common.errors import BusinessRuleViolation, Conflict, NotFound
from app.common.text import slugify
from app.extensions import db
from app.modules.audit import service as audit
from app.modules.catalog.models import Category, Product, ProductImage, ProductVariant
from app.modules.inventory import service as inventory


def _unique_slug(model, base: str, exclude_id: int | None = None) -> str:
    slug, n = base, 2
    while True:
        stmt = select(model.id).where(model.slug == slug)
        if exclude_id is not None:
            stmt = stmt.where(model.id != exclude_id)
        if db.session.execute(stmt).first() is None:
            return slug
        slug = f"{base}-{n}"
        n += 1


# --- categories ------------------------------------------------------------


def get_category(category_id: int) -> Category:
    category = db.session.get(Category, category_id)
    if category is None:
        raise NotFound("Category not found")
    return category


def _check_parent(category_id: int | None, parent_id: int | None) -> None:
    if parent_id is None:
        return
    parent = get_category(parent_id)
    # Walk up from the new parent; finding ourselves would create a cycle.
    seen: set[int] = set()
    node: Category | None = parent
    while node is not None:
        if node.id == category_id or node.id in seen:
            raise BusinessRuleViolation("A category cannot be inside itself", code="category_cycle")
        seen.add(node.id)
        node = db.session.get(Category, node.parent_id) if node.parent_id else None


def create_category(data: dict) -> Category:
    _check_parent(None, data.get("parent_id"))
    if data.get("slug"):
        if db.session.execute(select(Category.id).where(Category.slug == data["slug"])).first():
            raise Conflict("Slug already in use", code="slug_taken")
    else:
        data["slug"] = _unique_slug(Category, slugify(data["name"]))
    category = Category(**data)
    db.session.add(category)
    db.session.flush()
    audit.record("category.created", "category", category.id, {"name": category.name})
    db.session.commit()
    return category


def update_category(category_id: int, changes: dict) -> Category:
    category = get_category(category_id)
    if "parent_id" in changes:
        _check_parent(category.id, changes["parent_id"])
    if changes.get("slug") and changes["slug"] != category.slug:
        exists_ = db.session.execute(
            select(Category.id).where(Category.slug == changes["slug"], Category.id != category.id)
        ).first()
        if exists_:
            raise Conflict("Slug already in use", code="slug_taken")
    for key, value in changes.items():
        if value is not None or key == "parent_id":
            setattr(category, key, value)
    audit.record("category.updated", "category", category.id, changes)
    db.session.commit()
    return category


def delete_category(category_id: int) -> None:
    category = get_category(category_id)
    has_children = db.session.execute(
        select(exists().where(Category.parent_id == category.id))
    ).scalar()
    has_products = db.session.execute(
        select(exists().where(Product.category_id == category.id))
    ).scalar()
    if has_children or has_products:
        raise BusinessRuleViolation(
            "Move or delete the subcategories and products first", code="category_in_use"
        )
    audit.record("category.deleted", "category", category.id, {"name": category.name})
    db.session.delete(category)
    db.session.commit()


def category_tree() -> list[dict]:
    rows = (
        db.session.execute(
            select(Category)
            .where(Category.is_active.is_(True))
            .order_by(Category.position, Category.name)
        )
        .scalars()
        .all()
    )
    nodes: dict[int, dict[str, Any]] = {
        c.id: {"id": c.id, "name": c.name, "slug": c.slug, "children": []} for c in rows
    }
    roots = []
    for c in rows:
        if c.parent_id and c.parent_id in nodes:
            nodes[c.parent_id]["children"].append(nodes[c.id])
        elif c.parent_id is None:
            roots.append(nodes[c.id])
    return roots


def descendant_ids(category_id: int) -> list[int]:
    """The category and all of its subcategories, via a recursive query."""
    base = select(Category.id).where(Category.id == category_id).cte("tree", recursive=True)
    tree = base.union_all(select(Category.id).where(Category.parent_id == base.c.id))
    return list(db.session.execute(select(tree.c.id)).scalars())


# --- products --------------------------------------------------------------


def get_product(product_id: int) -> Product:
    product = db.session.get(Product, product_id)
    if product is None:
        raise NotFound("Product not found")
    return product


def get_active_product_by_slug(slug: str) -> Product:
    product = db.session.execute(
        select(Product).where(Product.slug == slug, Product.status == "active")
    ).scalar_one_or_none()
    if product is None:
        raise NotFound("Product not found")
    return product


def create_product(data: dict) -> Product:
    if data.get("category_id") is not None:
        get_category(data["category_id"])
    if data.get("slug"):
        if db.session.execute(select(Product.id).where(Product.slug == data["slug"])).first():
            raise Conflict("Slug already in use", code="slug_taken")
    else:
        data["slug"] = _unique_slug(Product, slugify(data["name"], 200))
    product = Product(**data)
    db.session.add(product)
    db.session.flush()
    audit.record("product.created", "product", product.id, {"name": product.name})
    db.session.commit()
    return product


def update_product(product_id: int, changes: dict) -> Product:
    product = get_product(product_id)
    if changes.get("category_id") is not None:
        get_category(changes["category_id"])
    if changes.get("slug") and changes["slug"] != product.slug:
        taken = db.session.execute(
            select(Product.id).where(Product.slug == changes["slug"], Product.id != product.id)
        ).first()
        if taken:
            raise Conflict("Slug already in use", code="slug_taken")
    if changes.get("status") == "active" and not any(v.is_active for v in product.variants):
        raise BusinessRuleViolation(
            "Add at least one active variant before publishing", code="no_active_variant"
        )
    before = {k: getattr(product, k) for k in changes}
    for key, value in changes.items():
        if value is not None or key == "category_id":
            setattr(product, key, value)
    audit.record("product.updated", "product", product.id, {"before": before, "after": changes})
    db.session.commit()
    return product


# --- variants --------------------------------------------------------------


def get_variant(variant_id: int) -> ProductVariant:
    variant = db.session.get(ProductVariant, variant_id)
    if variant is None:
        raise NotFound("Variant not found")
    return variant


def create_variant(product_id: int, data: dict) -> ProductVariant:
    product = get_product(product_id)
    threshold = data.pop("low_stock_threshold", 5)
    variant = ProductVariant(product_id=product.id, **data)
    db.session.add(variant)
    try:
        db.session.flush()
    except IntegrityError as exc:
        db.session.rollback()
        raise Conflict("SKU already exists", code="sku_taken") from exc
    item = inventory.ensure_item(variant.id)
    item.low_stock_threshold = threshold
    audit.record(
        "variant.created", "variant", variant.id, {"sku": variant.sku, "price": variant.price}
    )
    db.session.commit()
    return variant


def update_variant(variant_id: int, changes: dict) -> ProductVariant:
    variant = get_variant(variant_id)
    before = {k: getattr(variant, k) for k in changes}
    for key, value in changes.items():
        if value is not None or key in {
            "compare_at_price",
            "sale_price",
            "sale_starts_at",
            "sale_ends_at",
        }:
            setattr(variant, key, value)
    _validate_variant_prices(variant)
    audit.record(
        "variant.updated",
        "variant",
        variant.id,
        {
            "before": {k: str(v) for k, v in before.items()},
            "after": {k: str(v) for k, v in changes.items()},
        },
    )
    try:
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        raise BusinessRuleViolation(
            "Variant prices are inconsistent", code="invalid_prices"
        ) from exc
    return variant


def _validate_variant_prices(v: ProductVariant) -> None:
    if v.compare_at_price is not None and v.compare_at_price <= v.price:
        raise BusinessRuleViolation("compare_at_price must be greater than price")
    if v.sale_price is not None and v.sale_price >= v.price:
        raise BusinessRuleViolation("sale_price must be lower than price")
    if v.sale_starts_at and v.sale_ends_at and v.sale_ends_at <= v.sale_starts_at:
        raise BusinessRuleViolation("sale_ends_at must be after sale_starts_at")


def product_counts_by_status() -> dict[str, int]:
    rows = db.session.execute(select(Product.status, func.count()).group_by(Product.status)).all()
    return {status: int(n) for status, n in rows}


def images_for(product_id: int) -> list[ProductImage]:
    return list(
        db.session.execute(
            select(ProductImage)
            .where(ProductImage.product_id == product_id)
            .order_by(ProductImage.position, ProductImage.id)
        ).scalars()
    )
