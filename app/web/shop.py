"""Storefront browsing: home, shop listing, categories, search and product pages."""

from __future__ import annotations

import time
from dataclasses import dataclass

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    url_for,
)
from pydantic import ValidationError
from sqlalchemy import func, select

from app.common.errors import AppError
from app.common.pagination import paginate
from app.extensions import db
from app.modules.catalog import queries
from app.modules.catalog import service as catalog
from app.modules.catalog.images import public_url
from app.modules.catalog.models import Category, Product
from app.modules.catalog.schemas import ProductQuery
from app.modules.inventory.service import available_map
from app.modules.pricing.service import sale_active, unit_price
from app.modules.reviews import service as reviews
from app.modules.reviews.models import Review
from app.web import session as web_session
from app.web.helpers import money
from app.web.page_cache import cached_page

bp = Blueprint("shop", __name__)

COLOR_SWATCHES = {
    "black": "#1c1b19",
    "ivory": "#efe9dc",
    "white": "#f7f5f0",
    "camel": "#b48a5a",
    "sand": "#d8c7a8",
    "olive": "#6b6a45",
    "navy": "#243049",
    "charcoal": "#3b3a38",
    "stone": "#bdb5a6",
    "rust": "#9b4e2f",
    "sage": "#9aa58a",
    "chocolate": "#4e3426",
    "oat": "#e2d6c1",
    "grey": "#8d8a85",
    "ecru": "#e8dfcc",
    "burgundy": "#5e2028",
}
SORTS = [
    ("newest", "Newest"),
    ("price_asc", "Price, low to high"),
    ("price_desc", "Price, high to low"),
    ("name", "Name"),
]


@dataclass(frozen=True)
class NavCategory:
    """A small, cacheable copy of a top-level category for menus and filters."""

    id: int
    name: str
    slug: str
    description: str
    subtree: tuple[int, ...]


_CATEGORY_CACHE: dict[str, tuple[float, list[NavCategory]]] = {}


def _top_categories() -> list[NavCategory]:
    """Top-level categories with their subtrees. Cached briefly, since every page needs
    them three times (header, menu, footer) and they rarely change."""
    if "nav_categories" in g:
        return g.nav_categories
    ttl = 0 if current_app.testing else current_app.config.get("CATALOG_CACHE_SECONDS", 60)
    cached = _CATEGORY_CACHE.get("top")
    if cached and ttl and time.monotonic() - cached[0] < ttl:
        g.nav_categories = cached[1]
        return cached[1]
    rows = db.session.execute(
        select(Category.id, Category.parent_id, Category.name, Category.slug, Category.description)
        .where(Category.is_active.is_(True))
        .order_by(Category.position, Category.name)
    ).all()
    children: dict[int | None, list[int]] = {}
    for row in rows:
        children.setdefault(row.parent_id, []).append(row.id)

    def subtree(cid: int) -> tuple[int, ...]:
        out, stack = [], [cid]
        while stack:
            current = stack.pop()
            out.append(current)
            stack.extend(children.get(current, []))
        return tuple(out)

    top = [
        NavCategory(r.id, r.name, r.slug, r.description, subtree(r.id))
        for r in rows
        if r.parent_id is None
    ]
    _CATEGORY_CACHE["top"] = (time.monotonic(), top)
    g.nav_categories = top
    return top


@bp.get("/")
@cached_page
def home():
    categories = _top_categories()[:4]
    newest = list(
        db.session.execute(queries.filtered_products(ProductQuery(sort="newest")).limit(8))
        .scalars()
        .all()
    )
    # Product counts and each category's newest piece, in two queries for all categories.
    counts = dict(
        db.session.execute(
            select(Product.category_id, func.count())
            .where(Product.status == "active")
            .group_by(Product.category_id)
        ).all()
    )
    leads: dict[int, Product] = {}
    wanted = {cid: cat.id for cat in categories for cid in cat.subtree}
    for product in db.session.execute(
        select(Product)
        .where(Product.status == "active", Product.category_id.in_(list(wanted)))
        .order_by(Product.created_at.desc(), Product.id.desc())
    ).scalars():
        if product.category_id is not None:
            leads.setdefault(wanted[product.category_id], product)
    lead_products = [leads[c.id] for c in categories if c.id in leads]
    all_cards = queries.product_cards(newest + [p for p in lead_products if p not in newest])
    by_id = {c.product.id: c for c in all_cards}
    cards = [by_id[p.id] for p in newest]
    collections = []
    for cat in categories:
        lead = by_id.get(leads[cat.id].id) if cat.id in leads else None
        image = lead.images[0] if lead and lead.images else None
        collections.append((cat, image, sum(counts.get(cid, 0) for cid in cat.subtree)))
    hero_card = next((by_id[p.id] for p in lead_products if by_id[p.id].images), None) or next(
        (c for c in cards if c.images), None
    )
    story = next((c.images[-1] for c in cards if len(c.images) > 1), None)
    return render_template(
        "shop/home.html",
        cards=cards,
        collections=collections,
        hero_card=hero_card,
        story=story,
        image_url=public_url,
    )


def _listing(category: Category | None):
    args = request.args.to_dict()
    if category is not None:
        args["category"] = category.slug
    args.setdefault("per_page", "12")
    try:
        query = ProductQuery.model_validate(args)
    except ValidationError:
        query = ProductQuery(category=category.slug if category else None, per_page=12)
    try:
        products, total = paginate(queries.filtered_products(query), query.page, query.per_page)
    except AppError:
        abort(404)
    pages = max(1, -(-total // query.per_page))
    return render_template(
        "shop/listing.html",
        cards=queries.product_cards(products),
        total=total,
        query=query,
        category=category,
        categories=_top_categories(),
        sorts=SORTS,
        pages=pages,
        image_url=public_url,
    )


@bp.get("/shop")
@cached_page
def listing():
    return _listing(None)


@bp.get("/shop/<slug>")
@cached_page
def category_listing(slug: str):
    category = db.session.execute(
        select(Category).where(Category.slug == slug, Category.is_active.is_(True))
    ).scalar_one_or_none()
    if category is None:
        abort(404)
    return _listing(category)


@bp.get("/search")
def search():
    q = request.args.get("q", "").strip()[:200]
    return redirect(
        url_for("shop.listing", q=q, sort="relevance") if q else url_for("shop.listing")
    )


@bp.get("/products/<slug>")
@cached_page
def product(slug: str):
    try:
        item = catalog.get_active_product_by_slug(slug)
    except AppError:
        abort(404)
    variants = [v for v in item.variants if v.is_active]
    stock = available_map([v.id for v in variants])
    variant_data = [
        {
            "id": v.id,
            "options": v.options,
            "in_stock": stock[v.id] > 0,
            "low_stock": 0 < stock[v.id] <= 3,
            "on_sale": sale_active(v),
            "unit_price_label": money(unit_price(v)),
            "price_label": money(v.price),
        }
        for v in variants
    ]
    approved = list(
        db.session.execute(
            select(Review)
            .where(Review.product_id == item.id, Review.status == "approved")
            .order_by(Review.id.desc())
            .limit(10)
        ).scalars()
    )
    related_products = (
        list(
            db.session.execute(
                select(Product)
                .where(
                    Product.status == "active",
                    Product.category_id == item.category_id,
                    Product.id != item.id,
                )
                .order_by(Product.created_at.desc(), Product.id.desc())
                .limit(4)
            ).scalars()
        )
        if item.category_id
        else []
    )
    card, *related = queries.product_cards([item, *related_products])
    return render_template(
        "shop/product.html",
        product=item,
        card=card,
        variants=variants,
        stock=stock,
        variant_data=variant_data,
        color_map=COLOR_SWATCHES,
        reviews=approved,
        related=related,
        image_url=public_url,
        currency=current_app.config["STORE_CURRENCY"],
    )


@bp.post("/products/<slug>/reviews")
@web_session.login_required
def add_review(slug: str):
    try:
        item = catalog.get_active_product_by_slug(slug)
        rating = int(request.form.get("rating", "0"))
        if not 1 <= rating <= 5:
            raise ValueError
        reviews.create_review(
            web_session.required_user().id,
            item,
            rating,
            request.form.get("title", "")[:120],
            request.form.get("body", "")[:5000],
        )
        flash("Thank you. Your review will appear once it has been checked.", "success")
    except ValueError:
        flash("Choose a rating from 1 to 5.", "error")
    except AppError as err:
        flash(err.message, "error")
    return redirect(url_for("shop.product", slug=slug) + "#reviews")


@bp.app_template_global()
def nav_categories() -> list[NavCategory]:
    return _top_categories()


@bp.app_template_filter()
def stars(value: float | None) -> str:
    if value is None:
        return ""
    full = round(value)
    return "★" * full + "☆" * (5 - full)
