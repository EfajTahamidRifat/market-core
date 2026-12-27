"""Bag (cart), checkout, payment and order confirmation pages."""

from __future__ import annotations

import json
import uuid

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

from app.common.errors import AppError
from app.extensions import db, limiter
from app.modules.cart import service as carts
from app.modules.cart.models import MAX_LINE_QUANTITY
from app.modules.catalog.images import public_url
from app.modules.checkout import service as checkout_service
from app.modules.checkout.quote import build_quote
from app.modules.customers import service as customers
from app.modules.orders import service as orders
from app.modules.payments import service as payments
from app.modules.payments.providers import get_provider
from app.modules.payments.providers.signing import sign
from app.modules.shipping import service as shipping
from app.web import session as web_session
from app.web.cart_state import current_cart

bp = Blueprint("checkout", __name__)


def _items() -> list[tuple[int, int]]:
    cart = current_cart()
    return [(i.variant_id, i.quantity) for i in cart.items] if cart else []


def _images_for(quote) -> dict[int, str]:
    out: dict[int, str] = {}
    for line in quote.lines:
        images = line.product.images
        match = next((i for i in images if i.variant_id == line.variant.id), None)
        chosen = match or (images[0] if images else None)
        if chosen is not None:
            out[line.variant.id] = public_url(chosen)
    return out


@bp.get("/bag")
def bag():
    user = web_session.user()
    quote = build_quote(_items(), user_id=user.id if user else None)
    return render_template(
        "checkout/bag.html", quote=quote, images=_images_for(quote), max_qty=MAX_LINE_QUANTITY
    )


@bp.post("/bag/add")
@limiter.limit("120 per minute")
def bag_add():
    variant_id = request.form.get("variant_id", type=int)
    quantity = max(1, min(request.form.get("quantity", 1, type=int) or 1, MAX_LINE_QUANTITY))
    if not variant_id:
        flash("Choose a size first.", "error")
        return redirect(request.referrer or url_for("shop.listing"))
    cart = current_cart(create=True)
    try:
        carts.set_quantity(cart, variant_id, quantity, add=True)  # type: ignore[arg-type]
        flash("Added to your bag.", "success")
    except AppError as err:
        flash(err.message, "error")
    db.session.commit()
    return redirect(url_for("checkout.bag"))


@bp.post("/bag/update")
def bag_update():
    cart = current_cart()
    variant_id = request.form.get("variant_id", type=int)
    quantity = request.form.get("quantity", type=int)
    if cart is None or variant_id is None or quantity is None:
        return redirect(url_for("checkout.bag"))
    try:
        carts.set_quantity(cart, variant_id, max(0, min(quantity, MAX_LINE_QUANTITY)))
    except AppError:
        carts.remove(cart, variant_id)
    return redirect(url_for("checkout.bag"))


@bp.post("/bag/remove")
def bag_remove():
    cart = current_cart()
    variant_id = request.form.get("variant_id", type=int)
    if cart is not None and variant_id is not None:
        carts.remove(cart, variant_id)
        flash("Removed from your bag.", "success")
    return redirect(url_for("checkout.bag"))


@bp.route("/checkout", methods=["GET", "POST"])
@web_session.login_required
def checkout():
    user = web_session.required_user()
    items = _items()
    if not items:
        flash("Your bag is empty.", "error")
        return redirect(url_for("checkout.bag"))
    addresses = customers.list_addresses(user.id)
    selected_address = request.values.get("address_id", type=int) or (
        addresses[0].id if addresses else None
    )
    address = next((a for a in addresses if a.id == selected_address), None)
    methods = shipping.methods_for_country(address.country) if address else []
    method_code = request.values.get("shipping_method") or (methods[0].code if methods else None)
    coupon = (request.values.get("coupon_code") or "").strip() or None
    error = None
    quote = None
    try:
        quote = build_quote(
            items,
            user_id=user.id,
            country=address.country if address else None,
            region=address.region if address else "",
            shipping_method_code=method_code,
            coupon_code=coupon,
        )
    except AppError as err:
        error = err.message
        if coupon:
            coupon = None
            quote = build_quote(
                items,
                user_id=user.id,
                country=address.country if address else None,
                region=address.region if address else "",
                shipping_method_code=method_code,
            )

    if request.method == "POST" and request.form.get("action") == "place" and error is None:
        if address is None or method_code is None:
            error = "Add a delivery address first."
        else:
            data = {
                "address_id": address.id,
                "shipping_method": method_code,
                "coupon_code": coupon,
                "note": (request.form.get("note") or "")[:500] or None,
                "expected_total": request.form.get("expected_total", type=int),
            }
            try:
                result = checkout_service.checkout(user, data, request.form.get("idempotency_key"))
            except AppError as err:
                error = err.message
            else:
                return redirect(url_for("checkout.pay", number=result.order.number))

    return render_template(
        "checkout/checkout.html",
        addresses=addresses,
        address=address,
        methods=methods,
        method_code=method_code,
        coupon=coupon,
        quote=quote,
        error=error,
        idempotency_key=uuid.uuid4().hex,
        images=_images_for(quote) if quote else {},
    ), (422 if error and request.method == "POST" else 200)


def _order_for_user(number: str):
    try:
        return orders.get_customer_order(web_session.required_user().id, number)
    except AppError:
        abort(404)


@bp.get("/checkout/pay/<number>")
@web_session.login_required
def pay(number: str):
    order = _order_for_user(number)
    if order.status != "payment_pending":
        return redirect(url_for("checkout.complete", number=number))
    cfg = current_app.config
    return render_template(
        "checkout/pay.html",
        order=order,
        client_secret=payments.client_secret_for(order),
        provider=cfg["PAYMENT_PROVIDER"],
        publishable_key=cfg["STRIPE_PUBLISHABLE_KEY"],
        return_url=url_for("checkout.complete", number=number, _external=True),
        simulate=_simulation_allowed(),
    )


def _simulation_allowed() -> bool:
    cfg = current_app.config
    return cfg["PAYMENT_PROVIDER"] == "fake" and cfg["APP_ENV"] not in {"production", "staging"}


@bp.post("/checkout/pay/<number>/simulate")
@web_session.login_required
def simulate_payment(number: str):
    """Development only: complete a fake payment through the real signed-webhook path."""
    if not _simulation_allowed():
        abort(404)
    order = _order_for_user(number)
    payment = payments.latest_payment(order.id)
    if payment is None:
        abort(404)
    provider = get_provider()
    outcome = request.form.get("outcome", "succeeded")
    if outcome == "succeeded":
        provider.mark(payment.provider_payment_id, "succeeded")  # type: ignore[attr-defined]
    event = {
        "id": f"evt_sim_{uuid.uuid4().hex}",
        "type": "payment.succeeded" if outcome == "succeeded" else "payment.failed",
        "payment_id": payment.provider_payment_id,
        "amount": payment.amount,
        "currency": payment.currency,
        "error": None if outcome == "succeeded" else "Card declined (simulated)",
    }
    body = json.dumps(event).encode()
    secret = provider.webhook_secret  # type: ignore[attr-defined]
    payments.process_webhook(body, sign(body, secret))
    if outcome != "succeeded":
        flash("The payment was declined. Try again.", "error")
        return redirect(url_for("checkout.pay", number=number))
    return redirect(url_for("checkout.complete", number=number))


@bp.get("/checkout/complete/<number>")
@web_session.login_required
def complete(number: str):
    order = _order_for_user(number)
    return render_template(
        "checkout/complete.html", order=order, shipments=orders.shipments_for(order.id)
    )


@bp.get("/orders/<number>/status.json")
@web_session.login_required
def order_status(number: str):
    order = _order_for_user(number)
    return jsonify({"status": order.status})
