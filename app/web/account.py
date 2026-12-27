"""Sign-in, registration, password recovery and the customer account pages."""

from __future__ import annotations

from typing import Any

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select

from app.common.errors import AppError
from app.common.pagination import paginate
from app.extensions import db, limiter
from app.modules.catalog.service import get_product
from app.modules.customers import service as customers
from app.modules.customers.schemas import AddressIn, ProfileUpdate
from app.modules.identity import service as identity
from app.modules.orders import service as orders
from app.modules.orders.models import Order
from app.modules.payments import service as payments
from app.modules.refunds import service as refunds
from app.modules.refunds.models import Refund
from app.modules.reviews import service as reviews
from app.modules.reviews.models import WishlistItem
from app.web import forms
from app.web import session as web_session
from app.web.cart_state import GUEST_KEY

bp = Blueprint("account", __name__)


class LoginForm(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class RegisterForm(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class EmailForm(BaseModel):
    email: EmailStr


class ResetForm(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    new_password: str = Field(min_length=1, max_length=256)


class PasswordForm(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


def _sign_in(raw_token: str, user_id: int) -> None:
    from app.modules.cart import service as carts

    guest_raw = session.get(GUEST_KEY)
    web_session.start(raw_token)
    guest = carts.get_guest_cart(guest_raw)
    if guest is not None and guest.items:
        carts.merge_guest_into_user(guest, user_id)


@bp.route("/login", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def login():
    next_url = web_session.safe_next(request.values.get("next"), url_for("account.overview"))
    if web_session.user() is not None:
        return redirect(next_url)
    errors: dict[str, str] = {}
    if request.method == "POST":
        form, errors = forms.parse(LoginForm)
        if form is not None:
            try:
                raw, token = identity.login(form.email, form.password)
            except AppError as err:
                errors = {"__all__": err.message}
            else:
                _sign_in(raw, token.user_id)
                if token.user.is_staff and next_url == url_for("account.overview"):
                    next_url = url_for("admin.dashboard")
                flash("Welcome back.", "success")
                return redirect(next_url)
    return render_template("account/login.html", errors=errors, next_url=next_url), (
        422 if errors else 200
    )


@bp.route("/register", methods=["GET", "POST"])
@limiter.limit("10 per hour", methods=["POST"])
def register():
    errors: dict[str, str] = {}
    if request.method == "POST":
        form, errors = forms.parse(RegisterForm)
        if form is not None:
            try:
                identity.register(form.email, form.password, form.full_name)
                raw, token = identity.login(form.email, form.password)
            except AppError as err:
                errors = {"__all__": err.message}
                if isinstance(err.details, list):
                    errors["password"] = " ".join(err.details)
            else:
                _sign_in(raw, token.user_id)
                flash("Your account is ready. Check your email to confirm your address.", "success")
                return redirect(url_for("account.overview"))
    return render_template("account/register.html", errors=errors), 422 if errors else 200


@bp.post("/logout")
def logout():
    web_session.end()
    flash("You are signed out.", "success")
    return redirect(url_for("shop.home"))


@bp.route("/forgot-password", methods=["GET", "POST"])
@limiter.limit("5 per hour", methods=["POST"])
def forgot_password():
    sent = False
    errors: dict[str, str] = {}
    if request.method == "POST":
        form, errors = forms.parse(EmailForm)
        if form is not None:
            identity.request_password_reset(form.email)
            sent = True
    return render_template("account/forgot.html", sent=sent, errors=errors)


@bp.route("/reset-password", methods=["GET", "POST"])
@limiter.limit("10 per hour", methods=["POST"])
def reset_password():
    token = request.values.get("token", "")
    errors: dict[str, str] = {}
    if request.method == "POST":
        form, errors = forms.parse(ResetForm)
        if form is not None:
            try:
                identity.reset_password(form.token, form.new_password)
            except AppError as err:
                errors = {"__all__": err.message}
                if isinstance(err.details, list):
                    errors["new_password"] = " ".join(err.details)
            else:
                flash("Password updated. Sign in with your new password.", "success")
                return redirect(url_for("account.login"))
    return render_template("account/reset.html", token=token, errors=errors)


@bp.route("/verify-email", methods=["GET", "POST"])
def verify_email():
    token = request.values.get("token", "")
    if request.method == "POST":
        try:
            identity.verify_email(token)
            flash("Thank you, your email is confirmed.", "success")
            return redirect(url_for("account.overview"))
        except AppError as err:
            flash(err.message, "error")
    return render_template("account/verify.html", token=token)


@bp.post("/account/resend-verification")
@web_session.login_required
def resend_verification():
    identity.resend_verification(web_session.required_user().email)
    flash("We sent a new confirmation email.", "success")
    return redirect(url_for("account.overview"))


# --- account -------------------------------------------------------------------


@bp.get("/account")
@web_session.login_required
def overview():
    user = web_session.required_user()
    recent = list(
        db.session.execute(
            select(Order).where(Order.user_id == user.id).order_by(Order.id.desc()).limit(3)
        ).scalars()
    )
    return render_template("account/overview.html", recent=recent, section="overview")


@bp.get("/account/orders")
@web_session.login_required
def order_list():
    page = max(1, request.args.get("page", 1, type=int))
    stmt = (
        select(Order)
        .where(Order.user_id == web_session.required_user().id)
        .order_by(Order.id.desc())
    )
    rows, total = paginate(stmt, page, 10)
    return render_template(
        "account/orders.html",
        orders=rows,
        page=page,
        pages=max(1, -(-total // 10)),
        section="orders",
    )


def _my_order(number: str) -> Order:
    try:
        return orders.get_customer_order(web_session.required_user().id, number)
    except AppError:
        abort(404)


@bp.get("/account/orders/<number>")
@web_session.login_required
def order_detail(number: str):
    order = _my_order(number)
    refund_rows = list(
        db.session.execute(
            select(Refund).where(Refund.order_id == order.id).order_by(Refund.id)
        ).scalars()
    )
    return render_template(
        "account/order.html",
        order=order,
        shipments=orders.shipments_for(order.id),
        refunds=refund_rows,
        payment=payments.latest_payment(order.id),
        section="orders",
    )


@bp.post("/account/orders/<number>/cancel")
@web_session.login_required
def cancel_order(number: str):
    _my_order(number)
    try:
        orders.customer_cancel(web_session.required_user().id, number)
        flash("Your order is cancelled.", "success")
    except AppError as err:
        flash(err.message, "error")
    finally:
        payments.execute_queued_refunds()
    return redirect(url_for("account.order_detail", number=number))


@bp.post("/account/orders/<number>/refund")
@web_session.login_required
def request_refund(number: str):
    _my_order(number)
    reason = request.form.get("reason", "").strip()
    if len(reason) < 3:
        flash("Tell us briefly why you want a refund.", "error")
        return redirect(url_for("account.order_detail", number=number))
    try:
        refunds.request_refund(web_session.required_user().id, number, reason[:500], None)
        flash("We received your refund request.", "success")
    except AppError as err:
        flash(err.message, "error")
    return redirect(url_for("account.order_detail", number=number))


@bp.route("/account/profile", methods=["GET", "POST"])
@web_session.login_required
def profile():
    user = web_session.required_user()
    errors: dict[str, str] = {}
    if request.method == "POST" and request.form.get("form") == "password":
        form, errors = forms.parse(PasswordForm)
        if form is not None:
            try:
                identity.change_password(user, form.current_password, form.new_password)
            except AppError as err:
                errors = {"password_error": err.message}
                if isinstance(err.details, list):
                    errors["password_error"] = " ".join(err.details)
            else:
                flash("Password changed. Please sign in again.", "success")
                web_session.end()
                return redirect(url_for("account.login"))
    elif request.method == "POST":
        data: dict[str, Any] = request.form.to_dict()
        data["marketing_opt_in"] = forms.checkbox("marketing_opt_in")
        update, errors = forms.parse(ProfileUpdate, data)
        if update is not None:
            customers.update_profile(user, update.model_dump(exclude_unset=True))
            flash("Profile saved.", "success")
            return redirect(url_for("account.profile"))
    profile_row = customers.get_profile(user)
    db.session.commit()
    return render_template(
        "account/profile.html", profile=profile_row, errors=errors, section="profile"
    )


@bp.route("/account/addresses", methods=["GET", "POST"])
@web_session.login_required
def addresses():
    user = web_session.required_user()
    errors: dict[str, str] = {}
    if request.method == "POST":
        data: dict[str, Any] = request.form.to_dict()
        data["is_default"] = forms.checkbox("is_default")
        form, errors = forms.parse(AddressIn, data)
        if form is not None:
            try:
                customers.create_address(user.id, form.model_dump())
                flash("Address saved.", "success")
                back = web_session.safe_next(request.form.get("next"), url_for("account.addresses"))
                return redirect(back)
            except AppError as err:
                errors = {"__all__": err.message}
    return render_template(
        "account/addresses.html",
        addresses=customers.list_addresses(user.id),
        errors=errors,
        section="addresses",
    )


@bp.post("/account/addresses/<int:address_id>/delete")
@web_session.login_required
def delete_address(address_id: int):
    try:
        customers.delete_address(web_session.required_user().id, address_id)
        flash("Address removed.", "success")
    except AppError:
        abort(404)
    return redirect(url_for("account.addresses"))


@bp.post("/account/addresses/<int:address_id>/default")
@web_session.login_required
def default_address(address_id: int):
    try:
        customers.update_address(web_session.required_user().id, address_id, {"is_default": True})
    except AppError:
        abort(404)
    return redirect(url_for("account.addresses"))


@bp.get("/account/wishlist")
@web_session.login_required
def wishlist():
    from app.modules.catalog import queries
    from app.modules.catalog.images import public_url
    from app.modules.catalog.models import Product

    rows = list(
        db.session.execute(
            select(Product)
            .join(WishlistItem, WishlistItem.product_id == Product.id)
            .where(
                WishlistItem.user_id == web_session.required_user().id, Product.status == "active"
            )
            .order_by(WishlistItem.id.desc())
        ).scalars()
    )
    return render_template(
        "account/wishlist.html",
        cards=queries.product_cards(rows),
        image_url=public_url,
        section="wishlist",
    )


@bp.post("/account/wishlist")
@web_session.login_required
def wishlist_add():
    try:
        product = get_product(request.form.get("product_id", 0, type=int))
        if product.status != "active":
            abort(404)
        reviews.add_to_wishlist(web_session.required_user().id, product)
        flash("Saved to your wishlist.", "success")
        back = url_for("shop.product", slug=product.slug)
    except AppError as err:
        flash(err.message, "error")
        back = url_for("account.wishlist")
    return redirect(back)


@bp.post("/account/wishlist/<int:product_id>/remove")
@web_session.login_required
def wishlist_remove(product_id: int):
    reviews.remove_from_wishlist(web_session.required_user().id, product_id)
    return redirect(url_for("account.wishlist"))
