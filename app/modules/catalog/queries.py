"""Read-side catalog queries shared by the JSON API and the storefront pages."""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import Select, and_, exists, func, select

from app.common.errors import NotFound
from app.extensions import db
from app.modules.catalog import service
from app.modules.catalog.models import Category, Product, ProductImage, ProductVariant
from app.modules.catalog.schemas import ProductQuery
from app.modules.inventory.models import InventoryItem
from app.modules.inventory.service import available_map
from app.modules.pricing.service import effective_price_sql, sale_active, unit_price
from app.modules.reviews.service import rating_summaries


def filtered_products(query: ProductQuery) -> Select:
    price = effective_price_sql()
    variant_filter = and_(
        ProductVariant.product_id == Product.id, ProductVariant.is_active.is_(True)
    )
    min_price = select(func.min(price)).where(variant_filter).correlate(Product).scalar_subquery()
    stmt = select(Product).where(Product.status == "active")
    if query.q:
        ts_query = func.websearch_to_tsquery("simple", query.q)
        stmt = stmt.where(Product.search_vector.op("@@")(ts_query))
    if query.category:
        category = db.session.execute(
            select(Category).where(Category.slug == query.category, Category.is_active.is_(True))
        ).scalar_one_or_none()
        if category is None:
            raise NotFound("Category not found")
        stmt = stmt.where(Product.category_id.in_(service.descendant_ids(category.id)))
    if query.brand:
        stmt = stmt.where(func.lower(Product.brand) == query.brand.lower())
    if query.min_price is not None:
        stmt = stmt.where(exists().where(variant_filter, price >= query.min_price))
    if query.max_price is not None:
        stmt = stmt.where(exists().where(variant_filter, price <= query.max_price))
    if query.in_stock:
        stmt = stmt.where(
            exists().where(
                variant_filter,
                InventoryItem.variant_id == ProductVariant.id,
                InventoryItem.on_hand - InventoryItem.reserved > 0,
            )
        )
    if query.sort == "relevance" and query.q:
        rank = func.ts_rank(Product.search_vector, func.websearch_to_tsquery("simple", query.q))
        stmt = stmt.order_by(rank.desc(), Product.id.desc())
    elif query.sort == "price_asc":
        stmt = stmt.order_by(min_price.asc().nulls_last(), Product.id)
    elif query.sort == "price_desc":
        stmt = stmt.order_by(min_price.desc().nulls_last(), Product.id)
    elif query.sort == "name":
        stmt = stmt.order_by(Product.name, Product.id)
    else:
        stmt = stmt.order_by(Product.created_at.desc(), Product.id.desc())
    return stmt


@dataclass
class ProductCard:
    product: Product
    price_from: int | None
    compare_at: int | None
    on_sale: bool
    in_stock: bool
    images: list[ProductImage] = field(default_factory=list)
    rating: tuple[float | None, int] = (None, 0)
    colors: list[str] = field(default_factory=list)


def product_cards(products: list[Product]) -> list[ProductCard]:
    """Everything a product tile needs, in a fixed number of queries."""
    ids = [p.id for p in products]
    if not ids:
        return []
    variants = (
        db.session.execute(
            select(ProductVariant).where(
                ProductVariant.product_id.in_(ids), ProductVariant.is_active.is_(True)
            )
        )
        .scalars()
        .all()
    )
    stock = available_map([v.id for v in variants])
    images: dict[int, list[ProductImage]] = {}
    for img in db.session.execute(
        select(ProductImage)
        .where(ProductImage.product_id.in_(ids))
        .order_by(ProductImage.position, ProductImage.id)
    ).scalars():
        images.setdefault(img.product_id, []).append(img)
    ratings = rating_summaries(ids)
    by_product: dict[int, list[ProductVariant]] = {}
    for v in variants:
        by_product.setdefault(v.product_id, []).append(v)
    cards = []
    for p in products:
        vs = by_product.get(p.id, [])
        cheapest = min(vs, key=unit_price, default=None)
        on_sale = cheapest is not None and sale_active(cheapest)
        colors: list[str] = []
        for v in vs:
            color = v.options.get("color") or v.options.get("colour")
            if color and color not in colors:
                colors.append(color)
        cards.append(
            ProductCard(
                product=p,
                price_from=unit_price(cheapest) if cheapest else None,
                compare_at=(cheapest.price if on_sale else cheapest.compare_at_price)
                if cheapest
                else None,
                on_sale=on_sale,
                in_stock=any(stock[v.id] > 0 for v in vs),
                images=images.get(p.id, []),
                rating=ratings.get(p.id, (None, 0)),
                colors=colors,
            )
        )
    return cards
