"""Review and wishlist logic."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.common.errors import BusinessRuleViolation, Conflict, NotFound
from app.common.time import utcnow
from app.extensions import db
from app.modules.audit import service as audit
from app.modules.catalog.models import Product
from app.modules.orders.models import Order, OrderItem
from app.modules.reviews.models import Review, WishlistItem

WISHLIST_LIMIT = 200


def rating_summaries(product_ids: list[int]) -> dict[int, tuple[float | None, int]]:
    if not product_ids:
        return {}
    rows = db.session.execute(
        select(Review.product_id, func.avg(Review.rating), func.count())
        .where(Review.product_id.in_(product_ids), Review.status == "approved")
        .group_by(Review.product_id)
    ).all()
    return {pid: (round(float(avg), 2), int(n)) for pid, avg, n in rows}


def _delivered_order_with(user_id: int, product_id: int) -> int | None:
    return db.session.execute(
        select(Order.id)
        .join(OrderItem, OrderItem.order_id == Order.id)
        .where(
            Order.user_id == user_id,
            Order.status == "delivered",
            OrderItem.product_id == product_id,
        )
        .limit(1)
    ).scalar_one_or_none()


def create_review(user_id: int, product: Product, rating: int, title: str, body: str) -> Review:
    order_id = _delivered_order_with(user_id, product.id)
    if order_id is None:
        raise BusinessRuleViolation(
            "Only customers who received this product can review it", code="not_verified_buyer"
        )
    review = Review(
        product_id=product.id,
        user_id=user_id,
        order_id=order_id,
        rating=rating,
        title=title.strip(),
        body=body.strip(),
    )
    db.session.add(review)
    try:
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        raise Conflict("You already reviewed this product", code="already_reviewed") from exc
    return review


def moderate(review_id: int, approve: bool, moderator_id: int) -> Review:
    review = db.session.get(Review, review_id)
    if review is None:
        raise NotFound("Review not found")
    review.status = "approved" if approve else "rejected"
    review.moderated_by = moderator_id
    review.moderated_at = utcnow()
    audit.record(f"review.{review.status}", "review", review.id)
    db.session.commit()
    return review


def add_to_wishlist(user_id: int, product: Product) -> None:
    count = db.session.execute(
        select(func.count()).select_from(WishlistItem).where(WishlistItem.user_id == user_id)
    ).scalar_one()
    if count >= WISHLIST_LIMIT:
        raise BusinessRuleViolation("Your wishlist is full")
    exists_ = db.session.execute(
        select(WishlistItem.id).where(
            WishlistItem.user_id == user_id, WishlistItem.product_id == product.id
        )
    ).first()
    if exists_ is None:
        db.session.add(WishlistItem(user_id=user_id, product_id=product.id))
        db.session.commit()


def remove_from_wishlist(user_id: int, product_id: int) -> None:
    item = db.session.execute(
        select(WishlistItem).where(
            WishlistItem.user_id == user_id, WishlistItem.product_id == product_id
        )
    ).scalar_one_or_none()
    if item is not None:
        db.session.delete(item)
        db.session.commit()
