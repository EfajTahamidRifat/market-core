"""Storefront browsing: home, shop listing, categories, search and product pages."""

from __future__ import annotations

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from pydantic import ValidationError
from sqlalchemy import select

from app.common.errors import AppError
from app.common.pagination import paginate
from app.extensions import db
from app.modules.catalog import queries
from app.modules.catalog import service as catalog
from app.modules.catalog.images import public_url
from app.modules.catalog.models import Category
from app.modules.catalog.schemas import ProductQuery
from app.modules.inventory.service import available_map
from app.modules.pricing.service import sale_active, unit_price
from app.modules.reviews import service as reviews
from app.modules.reviews.models import Review
from app.web import session as web_session
from app.web.helpers import money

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


def _top_categories() -> list[Category]:
    return list(
        db.session.execute(
            select(Category)
            .where(Category.parent_id.is_(None), Category.is_active.is_(True))
            .order_by(Category.position, Category.name)
        ).scalars()
    )


@bp.get("/")
def home():
    newest, _ = paginate(queries.filtered_products(ProductQuery(sort="newest")), 1, 8)
    collections = []
    for category in _top_categories()[:4]:
        products, count = paginate(
            queries.filtered_products(ProductQuery(category=category.slug)), 1, 1
        )
        first = queries.product_cards(products)
        image = first[0].images[0] if first and first[0].images else None
        collections.append((category, image, count))
    cards = queries.product_cards(newest)
    # The hero shows the first collection's lead piece; the story band the newest one's detail.
    hero_card = next(
        (c for c in queries.product_cards(_first_products(collections)) if c.images), None
    ) or next((c for c in cards if c.images), None)
    story = next((c.images[-1] for c in cards if len(c.images) > 1), None)
    return render_template(
        "shop/home.html",
        cards=cards,
        collections=collections,
        hero_card=hero_card,
        story=story,
        image_url=public_url,
    )


def _first_products(collections: list) -> list:
    if not collections:
        return []
    products, _ = paginate(
        queries.filtered_products(ProductQuery(category=collections[0][0].slug)), 1, 1
    )
    return list(products)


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
def listing():
    return _listing(None)


@bp.get("/shop/<slug>")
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
    related_products, _ = paginate(
        queries.filtered_products(
            ProductQuery(category=item.category.slug if item.category else None)
        ),
        1,
        5,
    )
    related = [c for c in queries.product_cards(related_products) if c.product.id != item.id][:4]
    card = queries.product_cards([item])[0]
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
def nav_categories() -> list[Category]:
    return _top_categories()


@bp.app_template_filter()
def stars(value: float | None) -> str:
    if value is None:
        return ""
    full = round(value)
    return "★" * full + "☆" * (5 - full)
