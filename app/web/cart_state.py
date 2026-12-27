"""Finds the current visitor's cart: the account cart when signed in, otherwise a guest
cart whose token is kept in the session cookie."""

from __future__ import annotations

from flask import g, session

from app.modules.cart import service as carts
from app.modules.cart.models import Cart
from app.web import session as web_session

GUEST_KEY = "guest_cart"


def current_cart(create: bool = False) -> Cart | None:
    if "web_cart" in g and not create:
        return g.web_cart
    user = web_session.user()
    if user is not None:
        cart = carts.get_user_cart(user.id, create=create)
    else:
        cart = carts.get_guest_cart(session.get(GUEST_KEY))
        if cart is None and create:
            cart, raw = carts.create_guest_cart()
            session[GUEST_KEY] = raw
    g.web_cart = cart
    return cart


def cart_count() -> int:
    cart = current_cart()
    return sum(i.quantity for i in cart.items) if cart else 0


def merge_after_login(user_id: int) -> None:
    raw = session.get(GUEST_KEY)
    guest = carts.get_guest_cart(raw)
    if guest is not None and guest.items:
        carts.merge_guest_into_user(guest, user_id)
    session.pop(GUEST_KEY, None)
