"""Cart operations."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import delete, select

from app.common.errors import BusinessRuleViolation, NotFound
from app.common.time import utcnow
from app.extensions import db
from app.modules.cart.models import MAX_LINE_QUANTITY, MAX_LINES, Cart, CartItem
from app.modules.catalog.models import Product, ProductVariant
from app.modules.identity.tokens import hash_token, new_token

GUEST_CART_DAYS = 30


def get_user_cart(user_id: int, create: bool = True) -> Cart | None:
    cart = db.session.execute(select(Cart).where(Cart.user_id == user_id)).scalar_one_or_none()
    if cart is None and create:
        cart = Cart(user_id=user_id)
        db.session.add(cart)
        db.session.flush()
    return cart


def get_guest_cart(raw_token: str | None) -> Cart | None:
    if not raw_token or len(raw_token) > 200:
        return None
    return db.session.execute(
        select(Cart).where(Cart.guest_token_hash == hash_token(raw_token), Cart.user_id.is_(None))
    ).scalar_one_or_none()


def create_guest_cart() -> tuple[Cart, str]:
    raw = new_token()
    cart = Cart(guest_token_hash=hash_token(raw))
    db.session.add(cart)
    db.session.flush()
    return cart, raw


def _sellable_variant(variant_id: int) -> ProductVariant:
    variant = db.session.execute(
        select(ProductVariant)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(
            ProductVariant.id == variant_id,
            ProductVariant.is_active.is_(True),
            Product.status == "active",
        )
    ).scalar_one_or_none()
    if variant is None:
        raise NotFound("This item is not available")
    return variant


def set_quantity(cart: Cart, variant_id: int, quantity: int, *, add: bool = False) -> Cart:
    _sellable_variant(variant_id)
    line = next((i for i in cart.items if i.variant_id == variant_id), None)
    if line is None:
        if quantity <= 0:
            return cart
        if len(cart.items) >= MAX_LINES:
            raise BusinessRuleViolation(f"A cart can hold at most {MAX_LINES} different items")
        cart.items.append(
            CartItem(variant_id=variant_id, quantity=min(quantity, MAX_LINE_QUANTITY))
        )
    else:
        new_qty = line.quantity + quantity if add else quantity
        if new_qty <= 0:
            cart.items.remove(line)
        else:
            line.quantity = min(new_qty, MAX_LINE_QUANTITY)
    cart.updated_at = utcnow()
    db.session.commit()
    return cart


def remove(cart: Cart, variant_id: int) -> Cart:
    line = next((i for i in cart.items if i.variant_id == variant_id), None)
    if line is not None:
        cart.items.remove(line)
        db.session.commit()
    return cart


def merge_guest_into_user(guest: Cart, user_id: int) -> Cart:
    cart = get_user_cart(user_id)
    if cart is None:
        raise NotFound("Cart not found")
    existing = {i.variant_id: i for i in cart.items}
    for item in guest.items:
        if item.variant_id in existing:
            existing[item.variant_id].quantity = min(
                existing[item.variant_id].quantity + item.quantity, MAX_LINE_QUANTITY
            )
        elif len(cart.items) < MAX_LINES:
            cart.items.append(CartItem(variant_id=item.variant_id, quantity=item.quantity))
    db.session.delete(guest)
    db.session.commit()
    return cart


def clear_user_cart(user_id: int | None) -> None:
    if user_id is None:
        return
    cart = get_user_cart(user_id, create=False)
    if cart is not None:
        db.session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))


def purge_stale_guest_carts() -> int:
    cutoff = utcnow() - timedelta(days=GUEST_CART_DAYS)
    result = db.session.execute(
        delete(Cart).where(Cart.user_id.is_(None), Cart.updated_at < cutoff)
    )
    db.session.commit()
    return int(result.rowcount or 0)  # type: ignore[attr-defined]
