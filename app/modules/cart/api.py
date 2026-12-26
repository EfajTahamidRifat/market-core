"""Cart endpoints. Signed-in customers use their account cart. Guests send the
`X-Cart-Token` header returned when their cart was created."""

from __future__ import annotations

from flask import Blueprint, current_app, request
from pydantic import BaseModel, Field

from app.common.api import USER, endpoint
from app.common.errors import NotFound, ValidationFailed
from app.extensions import db, limiter
from app.modules.cart import service
from app.modules.cart.models import MAX_LINE_QUANTITY, Cart
from app.modules.checkout.quote import Quote, build_quote
from app.modules.identity.auth import current_user, load_current_user

bp = Blueprint("cart", __name__, url_prefix="/api/v1/cart")
TAGS = ["Cart"]


class CartLineOut(BaseModel):
    variant_id: int
    product_id: int
    product_slug: str
    product_name: str
    variant_name: str
    sku: str
    options: dict[str, str]
    quantity: int
    unit_price: int
    line_total: int
    available: int


class CartOut(BaseModel):
    currency: str
    items: list[CartLineOut]
    subtotal: int
    discount: int
    shipping: int
    tax: int
    total: int
    coupon_code: str | None
    problems: list[dict]
    guest_token: str | None = Field(
        default=None, description="Only returned when a new guest cart is created"
    )


class AddItemIn(BaseModel):
    variant_id: int
    quantity: int = Field(default=1, ge=1, le=MAX_LINE_QUANTITY)


class SetQuantityIn(BaseModel):
    quantity: int = Field(ge=0, le=MAX_LINE_QUANTITY)


class QuoteIn(BaseModel):
    country: str | None = Field(default=None, min_length=2, max_length=2)
    region: str = Field(default="", max_length=100)
    shipping_method: str | None = Field(default=None, max_length=40)
    coupon_code: str | None = Field(default=None, max_length=40)


def _resolve(create: bool) -> tuple[Cart | None, str | None]:
    user = load_current_user()
    if user is not None:
        return service.get_user_cart(user.id, create=create), None
    cart = service.get_guest_cart(request.headers.get("X-Cart-Token"))
    if cart is None and create:
        cart, raw = service.create_guest_cart()
        return cart, raw
    return cart, None


def render(
    cart: Cart | None, quote: Quote | None = None, guest_token: str | None = None
) -> CartOut:
    items = [(i.variant_id, i.quantity) for i in cart.items] if cart else []
    user = load_current_user()
    quote = quote or build_quote(items, user_id=user.id if user else None)
    return CartOut(
        currency=current_app.config["STORE_CURRENCY"],
        items=[
            CartLineOut(
                variant_id=line.variant.id,
                product_id=line.product.id,
                product_slug=line.product.slug,
                product_name=line.product.name,
                variant_name=line.variant.name,
                sku=line.variant.sku,
                options=line.variant.options,
                quantity=line.quantity,
                unit_price=line.unit_price,
                line_total=line.line_total,
                available=max(line.available, 0),
            )
            for line in quote.lines
        ],
        subtotal=quote.subtotal,
        discount=quote.discount,
        shipping=quote.shipping,
        tax=quote.tax,
        total=quote.total,
        coupon_code=quote.coupon_code,
        problems=quote.problems,
        guest_token=guest_token,
    )


@bp.get("")
@endpoint("Get the current cart", tags=TAGS, response=CartOut)
def get_cart():
    cart, _ = _resolve(create=False)
    return render(cart)


@bp.post("/items")
@limiter.limit("120 per minute")
@endpoint("Add an item to the cart", tags=TAGS, body=AddItemIn, response=CartOut)
def add_item(body: AddItemIn):
    cart, token = _resolve(create=True)
    if cart is None:
        raise NotFound("Cart not found")
    service.set_quantity(cart, body.variant_id, body.quantity, add=True)
    db.session.commit()
    return render(cart, guest_token=token)


@bp.put("/items/<int:variant_id>")
@endpoint("Set an item's quantity (0 removes it)", tags=TAGS, body=SetQuantityIn, response=CartOut)
def set_item(variant_id: int, body: SetQuantityIn):
    cart, _ = _resolve(create=False)
    if cart is None:
        raise NotFound("Cart not found")
    service.set_quantity(cart, variant_id, body.quantity)
    return render(cart)


@bp.delete("/items/<int:variant_id>")
@endpoint("Remove an item", tags=TAGS, response=CartOut)
def remove_item(variant_id: int):
    cart, _ = _resolve(create=False)
    if cart is None:
        raise NotFound("Cart not found")
    return render(service.remove(cart, variant_id))


@bp.post("/merge")
@endpoint(
    "Move a guest cart into the signed-in customer's cart", tags=TAGS, response=CartOut, auth=USER
)
def merge():
    guest = service.get_guest_cart(request.headers.get("X-Cart-Token"))
    if guest is None:
        raise ValidationFailed("Send the guest cart's X-Cart-Token header", code="no_guest_cart")
    return render(service.merge_guest_into_user(guest, current_user().id))


@bp.post("/quote")
@endpoint(
    "Preview totals with shipping, tax and a coupon", tags=TAGS, body=QuoteIn, response=CartOut
)
def quote(body: QuoteIn):
    cart, _ = _resolve(create=False)
    items = [(i.variant_id, i.quantity) for i in cart.items] if cart else []
    user = load_current_user()
    q = build_quote(
        items,
        user_id=user.id if user else None,
        country=body.country.upper() if body.country else None,
        region=body.region,
        shipping_method_code=body.shipping_method,
        coupon_code=body.coupon_code,
    )
    return render(cart, q)
