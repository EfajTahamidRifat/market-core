"""Reviews and wishlist endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from flask import Blueprint
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.common.api import USER, endpoint
from app.common.pagination import Page, PageQuery, paginate
from app.extensions import db, limiter
from app.modules.catalog.models import Product
from app.modules.catalog.service import get_active_product_by_slug, get_product
from app.modules.identity.auth import current_user
from app.modules.identity.models import User
from app.modules.reviews import service
from app.modules.reviews.models import Review, WishlistItem

bp = Blueprint("reviews", __name__, url_prefix="/api/v1")


class ReviewIn(BaseModel):
    rating: int = Field(ge=1, le=5)
    title: str = Field(default="", max_length=120)
    body: str = Field(default="", max_length=5000)


class ReviewOut(BaseModel):
    id: int
    rating: int
    title: str
    body: str
    author: str
    status: str
    created_at: datetime


class ReviewAdminQuery(PageQuery):
    status: Literal["pending", "approved", "rejected"] = "pending"


class WishlistItemOut(BaseModel):
    product_id: int
    slug: str
    name: str
    status: str
    added_at: datetime


class WishlistIn(BaseModel):
    product_id: int


def _first_name(user: User | None) -> str:
    if user is None or not user.full_name:
        return "Customer"
    return user.full_name.split()[0][:40]


def _review_out(review: Review) -> ReviewOut:
    return ReviewOut(
        id=review.id,
        rating=review.rating,
        title=review.title,
        body=review.body,
        author=_first_name(db.session.get(User, review.user_id)),
        status=review.status,
        created_at=review.created_at,
    )


@bp.get("/products/<slug>/reviews")
@endpoint(
    "Approved reviews for a product", tags=["Reviews"], query=PageQuery, response=Page[ReviewOut]
)
def product_reviews(slug: str, query: PageQuery):
    product = get_active_product_by_slug(slug)
    stmt = (
        select(Review)
        .where(Review.product_id == product.id, Review.status == "approved")
        .order_by(Review.id.desc())
    )
    rows, total = paginate(stmt, query.page, query.per_page)
    return Page[ReviewOut](
        items=[_review_out(r) for r in rows], page=query.page, per_page=query.per_page, total=total
    )


@bp.post("/products/<slug>/reviews")
@limiter.limit("10 per hour")
@endpoint(
    "Review a product you received (shown after moderation)",
    tags=["Reviews"],
    body=ReviewIn,
    response=ReviewOut,
    status=201,
    auth=USER,
)
def create_review(slug: str, body: ReviewIn):
    product = get_active_product_by_slug(slug)
    return _review_out(
        service.create_review(current_user().id, product, body.rating, body.title, body.body)
    )


@bp.get("/admin/reviews")
@endpoint(
    "Reviews waiting for moderation",
    tags=["Admin: Reviews"],
    query=ReviewAdminQuery,
    response=Page[ReviewOut],
    auth="reviews:moderate",
)
def admin_reviews(query: ReviewAdminQuery):
    stmt = select(Review).where(Review.status == query.status).order_by(Review.id)
    rows, total = paginate(stmt, query.page, query.per_page)
    return Page[ReviewOut](
        items=[_review_out(r) for r in rows], page=query.page, per_page=query.per_page, total=total
    )


@bp.post("/admin/reviews/<int:review_id>/approve")
@endpoint("Approve a review", tags=["Admin: Reviews"], response=ReviewOut, auth="reviews:moderate")
def approve_review(review_id: int):
    return _review_out(service.moderate(review_id, True, current_user().id))


@bp.post("/admin/reviews/<int:review_id>/reject")
@endpoint("Reject a review", tags=["Admin: Reviews"], response=ReviewOut, auth="reviews:moderate")
def reject_review(review_id: int):
    return _review_out(service.moderate(review_id, False, current_user().id))


@bp.get("/me/wishlist")
@endpoint("My wishlist", tags=["Wishlist"], response=list[WishlistItemOut], auth=USER)
def wishlist():
    rows = db.session.execute(
        select(WishlistItem, Product)
        .join(Product, Product.id == WishlistItem.product_id)
        .where(WishlistItem.user_id == current_user().id)
        .order_by(WishlistItem.id.desc())
    ).all()
    return [
        WishlistItemOut(
            product_id=p.id, slug=p.slug, name=p.name, status=p.status, added_at=w.created_at
        ).model_dump(mode="json")
        for w, p in rows
    ]


@bp.post("/me/wishlist")
@endpoint("Add a product to my wishlist", tags=["Wishlist"], body=WishlistIn, status=204, auth=USER)
def add_wishlist(body: WishlistIn):
    product = get_product(body.product_id)
    if product.status != "active":
        from app.common.errors import NotFound

        raise NotFound("Product not found")
    service.add_to_wishlist(current_user().id, product)


@bp.delete("/me/wishlist/<int:product_id>")
@endpoint("Remove a product from my wishlist", tags=["Wishlist"], status=204, auth=USER)
def remove_wishlist(product_id: int):
    service.remove_from_wishlist(current_user().id, product_id)
