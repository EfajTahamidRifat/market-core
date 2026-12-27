"""Admin console pages. Every view checks the same permission as its API counterpart."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, or_, select

from app.common.errors import AppError
from app.common.pagination import paginate
from app.common.time import utcnow
from app.extensions import db
from app.modules.analytics import service as analytics
from app.modules.audit.models import AuditLog
from app.modules.catalog import images as image_service
from app.modules.catalog import service as catalog
from app.modules.catalog.models import Category, Product, ProductVariant
from app.modules.catalog.schemas import (
    CategoryIn,
    ProductIn,
    ProductUpdate,
    VariantIn,
    VariantUpdate,
)
from app.modules.customers import service as customers
from app.modules.identity.models import User
from app.modules.inventory import service as inventory
from app.modules.inventory.models import InventoryItem, InventoryMovement
from app.modules.orders import service as orders
from app.modules.orders.models import Order
from app.modules.orders.state import ORDER_STATUSES
from app.modules.payments import service as payments
from app.modules.promotions import service as promotions
from app.modules.promotions.models import Coupon
from app.modules.refunds import service as refunds
from app.modules.refunds.models import Refund
from app.modules.reviews import service as reviews
from app.modules.reviews.models import Review
from app.modules.shipping import service as shipping
from app.modules.shipping.models import ShippingMethod, TaxRate
from app.web import forms
from app.web import session as web_session

bp = Blueprint("admin", __name__, url_prefix="/admin")
PER_PAGE = 25


def _page() -> int:
    return max(1, request.args.get("page", 1, type=int))


def _pages(total: int) -> int:
    return max(1, -(-total // PER_PAGE))


def _back(default: str) -> str:
    return web_session.safe_next(request.form.get("next"), default)


def _parse_money(value: str | None) -> int | None:
    """Turn "12.50" into 1250 minor units. Empty means None."""
    if value is None or value.strip() == "":
        return None
    text = value.strip().replace(",", "")
    whole, _, frac = text.partition(".")
    if not whole.lstrip("-").isdigit() or (frac and (not frac.isdigit() or len(frac) > 2)):
        raise ValueError("Enter an amount like 49.00")
    return int(whole) * 100 + int((frac + "00")[:2]) * (1 if not whole.startswith("-") else -1)


# --- dashboard ----------------------------------------------------------------


@bp.get("/")
@web_session.staff_required()
def dashboard():
    end = utcnow()
    start = end - timedelta(days=30)
    summary = analytics.summary(start, end) if web_session.can("analytics:read") else None
    daily = analytics.daily(start, end) if summary else []
    top = analytics.top_products(start, end, 5) if summary else []
    recent = list(db.session.execute(select(Order).order_by(Order.id.desc()).limit(8)).scalars())
    peak = max((d["revenue"] for d in daily), default=0)
    return render_template(
        "admin/dashboard.html",
        summary=summary,
        daily=daily,
        top=top,
        recent=recent,
        peak=peak,
        statuses=analytics.status_counts(),
        low_stock=analytics.low_stock_count(),
        open_refunds=db.session.execute(
            select(func.count()).select_from(Refund).where(Refund.status == "requested")
        ).scalar_one(),
        section="dashboard",
    )


# --- products -----------------------------------------------------------------


@bp.get("/products")
@web_session.staff_required("catalog:write")
def products():
    stmt = select(Product).order_by(Product.id.desc())
    status = request.args.get("status")
    q = request.args.get("q", "").strip()
    if status in {"draft", "active", "archived"}:
        stmt = stmt.where(Product.status == status)
    if q:
        stmt = stmt.where(Product.name.ilike(f"%{q[:100]}%"))
    rows, total = paginate(stmt, _page(), PER_PAGE)
    return render_template(
        "admin/products.html",
        products=rows,
        total=total,
        page=_page(),
        pages=_pages(total),
        status=status,
        q=q,
        section="products",
    )


def _categories() -> list[Category]:
    return list(db.session.execute(select(Category).order_by(Category.name)).scalars())


@bp.route("/products/new", methods=["GET", "POST"])
@web_session.staff_required("catalog:write")
def product_new():
    errors: dict[str, str] = {}
    if request.method == "POST":
        data = request.form.to_dict()
        data["status"] = "draft"
        if not data.get("category_id"):
            data.pop("category_id", None)
        form, errors = forms.parse(ProductIn, data)
        if form is not None:
            try:
                product = catalog.create_product(form.model_dump())
                flash("Product created. Add a variant, then publish it.", "success")
                return redirect(url_for("admin.product_edit", product_id=product.id))
            except AppError as err:
                errors = {"__all__": err.message}
    return render_template(
        "admin/product_form.html",
        product=None,
        categories=_categories(),
        errors=errors,
        section="products",
    )


@bp.route("/products/<int:product_id>", methods=["GET", "POST"])
@web_session.staff_required("catalog:write")
def product_edit(product_id: int):
    try:
        product = catalog.get_product(product_id)
    except AppError:
        abort(404)
    errors: dict[str, str] = {}
    if request.method == "POST":
        data: dict[str, Any] = request.form.to_dict()
        data["category_id"] = data.get("category_id") or None
        form, errors = forms.parse(ProductUpdate, data)
        if form is not None:
            try:
                catalog.update_product(product_id, form.model_dump(exclude_unset=True))
                flash("Product saved.", "success")
                return redirect(url_for("admin.product_edit", product_id=product_id))
            except AppError as err:
                errors = {"__all__": err.message}
    stock = {
        i.variant_id: i
        for i in db.session.execute(
            select(InventoryItem).where(
                InventoryItem.variant_id.in_([v.id for v in product.variants])
            )
        ).scalars()
    }
    return render_template(
        "admin/product_form.html",
        product=product,
        categories=_categories(),
        errors=errors,
        stock=stock,
        image_url=image_service.public_url,
        section="products",
    )


@bp.post("/products/<int:product_id>/variants")
@web_session.staff_required("catalog:write")
def variant_add(product_id: int):
    data = request.form.to_dict()
    options = {}
    for key in ("size", "color"):
        if data.get(key, "").strip():
            options[key] = data[key].strip()
    try:
        payload = {
            "sku": data.get("sku", ""),
            "name": data.get("name") or " / ".join(options.values()),
            "options": options,
            "price": _parse_money(data.get("price")),
            "compare_at_price": _parse_money(data.get("compare_at_price")),
            "weight_grams": int(data.get("weight_grams") or 0),
        }
        variant = catalog.create_variant(product_id, VariantIn.model_validate(payload).model_dump())
        initial = int(data.get("initial_stock") or 0)
        if initial > 0:
            inventory.adjust(
                variant.id, initial, "restock", "Initial stock", web_session.required_user().id
            )
            db.session.commit()
        flash(f"Variant {variant.sku} added.", "success")
    except (ValueError, ValidationError) as err:
        flash(_first_error(err), "error")
    except AppError as err:
        flash(err.message, "error")
    return redirect(url_for("admin.product_edit", product_id=product_id) + "#variants")


def _first_error(err: Exception) -> str:
    if isinstance(err, ValidationError):
        first = err.errors(include_url=False)[0]
        field = ".".join(str(p) for p in first["loc"]) or "value"
        return f"{field}: {first['msg'].removeprefix('Value error, ')}"
    return str(err)


@bp.post("/variants/<int:variant_id>")
@web_session.staff_required("catalog:write")
def variant_update(variant_id: int):
    data = request.form.to_dict()
    try:
        variant = catalog.get_variant(variant_id)
        changes = VariantUpdate.model_validate(
            {
                "price": _parse_money(data.get("price")),
                "sale_price": _parse_money(data.get("sale_price")),
                "is_active": forms.checkbox("is_active"),
            }
        ).model_dump(exclude_unset=True)
        if changes.get("price") is None:
            changes.pop("price", None)
        catalog.update_variant(variant_id, changes)
        flash(f"Variant {variant.sku} saved.", "success")
        return redirect(url_for("admin.product_edit", product_id=variant.product_id) + "#variants")
    except (ValueError, ValidationError) as err:
        flash(_first_error(err), "error")
    except AppError as err:
        flash(err.message, "error")
    return redirect(request.referrer or url_for("admin.products"))


@bp.post("/products/<int:product_id>/images")
@web_session.staff_required("catalog:write")
def image_upload(product_id: int):
    try:
        variant_id = request.form.get("variant_id", type=int)
        image_service.save_upload(
            product_id, request.files.get("file"), request.form.get("alt_text", ""), variant_id
        )
        flash("Image uploaded.", "success")
    except AppError as err:
        flash(err.message, "error")
    return redirect(url_for("admin.product_edit", product_id=product_id) + "#images")


@bp.post("/images/<int:image_id>/delete")
@web_session.staff_required("catalog:write")
def image_delete(image_id: int):
    try:
        image_service.delete_image(image_id)
        flash("Image deleted.", "success")
    except AppError as err:
        flash(err.message, "error")
    return redirect(_back(url_for("admin.products")))


# --- categories ---------------------------------------------------------------


@bp.route("/categories", methods=["GET", "POST"])
@web_session.staff_required("catalog:write")
def categories():
    errors: dict[str, str] = {}
    if request.method == "POST":
        data: dict[str, Any] = request.form.to_dict()
        data["parent_id"] = data.get("parent_id") or None
        form, errors = forms.parse(CategoryIn, data)
        if form is not None:
            try:
                catalog.create_category(form.model_dump())
                flash("Category created.", "success")
                return redirect(url_for("admin.categories"))
            except AppError as err:
                errors = {"__all__": err.message}
    counts = dict(
        db.session.execute(
            select(Product.category_id, func.count()).group_by(Product.category_id)
        ).all()
    )
    return render_template(
        "admin/categories.html",
        categories=_categories(),
        counts=counts,
        errors=errors,
        section="categories",
    )


@bp.post("/categories/<int:category_id>/delete")
@web_session.staff_required("catalog:write")
def category_delete(category_id: int):
    try:
        catalog.delete_category(category_id)
        flash("Category deleted.", "success")
    except AppError as err:
        flash(err.message, "error")
    return redirect(url_for("admin.categories"))


# --- inventory ----------------------------------------------------------------


@bp.get("/inventory")
@web_session.staff_required("inventory:write")
def inventory_list():
    stmt = (
        select(InventoryItem, ProductVariant, Product)
        .join(ProductVariant, ProductVariant.id == InventoryItem.variant_id)
        .join(Product, Product.id == ProductVariant.product_id)
        .order_by((InventoryItem.on_hand - InventoryItem.reserved).asc(), ProductVariant.sku)
    )
    if request.args.get("low") == "1":
        stmt = stmt.where(
            InventoryItem.on_hand - InventoryItem.reserved <= InventoryItem.low_stock_threshold
        )
    total = db.session.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.session.execute(stmt.limit(PER_PAGE).offset((_page() - 1) * PER_PAGE)).all()
    return render_template(
        "admin/inventory.html",
        rows=rows,
        page=_page(),
        pages=_pages(total),
        low=request.args.get("low"),
        section="inventory",
    )


@bp.post("/inventory/<int:variant_id>/adjust")
@web_session.staff_required("inventory:write")
def inventory_adjust(variant_id: int):
    delta = request.form.get("delta", type=int)
    if not delta:
        flash("Enter a positive or negative number.", "error")
    else:
        try:
            catalog.get_variant(variant_id)
            reason = "restock" if delta > 0 else "adjustment"
            inventory.adjust(
                variant_id,
                delta,
                reason,
                request.form.get("note", "")[:255],
                web_session.required_user().id,
            )
            from app.modules.audit import service as audit

            audit.record("inventory.adjusted", "variant", variant_id, {"delta": delta})
            db.session.commit()
            flash("Stock updated.", "success")
        except AppError as err:
            flash(err.message, "error")
    return redirect(_back(url_for("admin.inventory_list")))


@bp.get("/inventory/<int:variant_id>")
@web_session.staff_required("inventory:write")
def inventory_history(variant_id: int):
    try:
        variant = catalog.get_variant(variant_id)
    except AppError:
        abort(404)
    moves = list(
        db.session.execute(
            select(InventoryMovement)
            .where(InventoryMovement.variant_id == variant_id)
            .order_by(InventoryMovement.id.desc())
            .limit(100)
        ).scalars()
    )
    return render_template(
        "admin/inventory_history.html",
        variant=variant,
        moves=moves,
        item=db.session.get(InventoryItem, variant_id),
        section="inventory",
    )


# --- orders -------------------------------------------------------------------


@bp.get("/orders")
@web_session.staff_required("orders:read")
def order_list():
    stmt = select(Order).order_by(Order.id.desc())
    status = request.args.get("status")
    q = request.args.get("q", "").strip()
    if status in ORDER_STATUSES:
        stmt = stmt.where(Order.status == status)
    if q:
        stmt = stmt.where(or_(Order.number == q.upper(), func.lower(Order.email) == q.lower()))
    rows, total = paginate(stmt, _page(), PER_PAGE)
    return render_template(
        "admin/orders.html",
        orders=rows,
        page=_page(),
        pages=_pages(total),
        status=status,
        q=q,
        statuses=ORDER_STATUSES,
        section="orders",
    )


@bp.get("/orders/<int:order_id>")
@web_session.staff_required("orders:read")
def order_detail(order_id: int):
    try:
        order = orders.get_order(order_id)
    except AppError:
        abort(404)
    return render_template(
        "admin/order.html",
        order=order,
        shipments=orders.shipments_for(order.id),
        payments=payments.payments_for(order.id),
        events=payments.events_for_order(order.id),
        refunds=list(
            db.session.execute(select(Refund).where(Refund.order_id == order.id)).scalars()
        ),
        section="orders",
    )


@bp.post("/orders/<int:order_id>/action")
@web_session.staff_required("orders:write")
def order_action(order_id: int):
    actor = web_session.required_user()
    action = request.form.get("action")
    try:
        if action == "processing":
            orders.mark_processing(order_id, actor.id)
        elif action == "ship":
            carrier = request.form.get("carrier", "").strip()[:60]
            tracking = request.form.get("tracking_number", "").strip()[:100]
            url = request.form.get("tracking_url", "").strip()[:500]
            if not carrier or not tracking:
                raise ValueError("Enter the carrier and tracking number.")
            if url and not url.startswith("https://"):
                raise ValueError("Tracking links must start with https://")
            orders.ship(order_id, carrier, tracking, url, actor.id)
        elif action == "deliver":
            orders.deliver(order_id, actor.id)
        elif action == "cancel":
            reason = request.form.get("reason", "").strip() or "Cancelled by staff"
            order = orders.lock_order(order_id)
            if order.status in {"pending", "payment_pending"}:
                payments.cancel_open_payments(order)
                if order.status in {"pending", "payment_pending"}:
                    orders.cancel_unpaid(order, reason[:255], actor_id=actor.id)
                db.session.commit()
                payments.execute_queued_refunds()
            elif order.status in {"paid", "processing"}:
                db.session.commit()
                if not web_session.can("refunds:write"):
                    abort(403)
                refunds.issue(order_id, order.refundable_amount, reason[:500], True, actor.id)
            else:
                raise ValueError(
                    "Shipped or closed orders cannot be cancelled. Issue a refund instead."
                )
        else:
            abort(400)
        flash("Order updated.", "success")
    except ValueError as err:
        db.session.rollback()
        flash(str(err), "error")
    except AppError as err:
        flash(err.message, "error")
    return redirect(url_for("admin.order_detail", order_id=order_id))


# --- refunds ------------------------------------------------------------------


@bp.get("/refunds")
@web_session.staff_required("refunds:write")
def refund_list():
    status = request.args.get("status", "requested")
    stmt = select(Refund).order_by(Refund.id.desc())
    if status != "all":
        stmt = stmt.where(Refund.status == status)
    rows, total = paginate(stmt, _page(), PER_PAGE)
    order_numbers = (
        dict(
            db.session.execute(
                select(Order.id, Order.number).where(Order.id.in_([r.order_id for r in rows]))
            ).all()
        )
        if rows
        else {}
    )
    return render_template(
        "admin/refunds.html",
        refunds=rows,
        status=status,
        numbers=order_numbers,
        page=_page(),
        pages=_pages(total),
        section="refunds",
    )


@bp.post("/refunds/<int:refund_id>/<decision>")
@web_session.staff_required("refunds:write")
def refund_decide(refund_id: int, decision: str):
    actor = web_session.required_user()
    note = request.form.get("note", "").strip()[:500]
    try:
        if decision == "approve":
            refunds.approve(refund_id, actor.id, forms.checkbox("restock"), note)
            flash("Refund approved and sent to the payment provider.", "success")
        elif decision == "reject":
            refunds.reject(refund_id, actor.id, note or "Not eligible")
            flash("Refund request rejected.", "success")
        else:
            abort(404)
    except AppError as err:
        flash(err.message, "error")
    return redirect(_back(url_for("admin.refund_list")))


@bp.post("/orders/<int:order_id>/refund")
@web_session.staff_required("refunds:write")
def refund_issue(order_id: int):
    try:
        amount = _parse_money(request.form.get("amount"))
        if not amount:
            raise ValueError("Enter an amount to refund.")
        refunds.issue(
            order_id,
            amount,
            request.form.get("reason", "Refund")[:500] or "Refund",
            forms.checkbox("restock"),
            web_session.required_user().id,
        )
        flash("Refund sent to the payment provider.", "success")
    except ValueError as err:
        flash(str(err), "error")
    except AppError as err:
        flash(err.message, "error")
    return redirect(url_for("admin.order_detail", order_id=order_id))


# --- customers ----------------------------------------------------------------


@bp.get("/customers")
@web_session.staff_required("customers:read")
def customer_list():
    stmt = select(User).where(User.is_staff.is_(False)).order_by(User.id.desc())
    q = request.args.get("q", "").strip()
    if q:
        like = f"%{q.lower()[:100]}%"
        stmt = stmt.where(
            or_(func.lower(User.email).like(like), func.lower(User.full_name).like(like))
        )
    rows, total = paginate(stmt, _page(), PER_PAGE)
    counts = (
        dict(
            db.session.execute(
                select(Order.user_id, func.count())
                .where(Order.user_id.in_([u.id for u in rows]))
                .group_by(Order.user_id)
            ).all()
        )
        if rows
        else {}
    )
    return render_template(
        "admin/customers.html",
        customers=rows,
        counts=counts,
        q=q,
        page=_page(),
        pages=_pages(total),
        section="customers",
    )


@bp.post("/customers/<int:user_id>/<action>")
@web_session.staff_required("customers:write")
def customer_toggle(user_id: int, action: str):
    if action not in {"enable", "disable"}:
        abort(404)
    try:
        customers.set_customer_active(user_id, action == "enable")
        flash("Customer updated.", "success")
    except AppError as err:
        flash(err.message, "error")
    return redirect(_back(url_for("admin.customer_list")))


# --- promotions ---------------------------------------------------------------


class CouponForm(BaseModel):
    code: str = Field(min_length=3, max_length=40, pattern=r"^[A-Za-z0-9_\-]+$")
    kind: str = Field(pattern=r"^(percent|fixed|free_shipping)$")
    description: str = Field(default="", max_length=255)


@bp.route("/coupons", methods=["GET", "POST"])
@web_session.staff_required("promotions:write")
def coupons():
    if request.method == "POST":
        form, errors = forms.parse(CouponForm)
        try:
            if form is None:
                raise ValueError(next(iter(errors.values())))
            value_raw = request.form.get("value", "")
            if form.kind == "percent":
                value = int(value_raw or 0)
                if not 1 <= value <= 100:
                    raise ValueError("Percent must be between 1 and 100.")
            elif form.kind == "fixed":
                value = _parse_money(value_raw) or 0
                if value <= 0:
                    raise ValueError("Enter the discount amount.")
            else:
                value = 0
            promotions.create_coupon(
                {
                    "code": form.code,
                    "kind": form.kind,
                    "value": value,
                    "description": form.description,
                    "min_subtotal": _parse_money(request.form.get("min_subtotal")) or 0,
                    "usage_limit": request.form.get("usage_limit", type=int) or None,
                    "per_customer_limit": request.form.get("per_customer_limit", type=int) or 1,
                }
            )
            flash("Coupon created.", "success")
        except ValueError as err:
            flash(str(err), "error")
        except AppError as err:
            flash(err.message, "error")
        return redirect(url_for("admin.coupons"))
    rows = list(db.session.execute(select(Coupon).order_by(Coupon.id.desc())).scalars())
    return render_template("admin/coupons.html", coupons=rows, section="coupons")


@bp.post("/coupons/<int:coupon_id>/toggle")
@web_session.staff_required("promotions:write")
def coupon_toggle(coupon_id: int):
    coupon = db.session.get(Coupon, coupon_id)
    if coupon is None:
        abort(404)
    promotions.update_coupon(coupon_id, {"is_active": not coupon.is_active})
    return redirect(url_for("admin.coupons"))


# --- shipping and tax ---------------------------------------------------------


@bp.route("/shipping", methods=["GET", "POST"])
@web_session.staff_required("shipping:write")
def shipping_settings():
    if request.method == "POST":
        try:
            if request.form.get("form") == "tax":
                rate = request.form.get("rate", "").strip()
                rate_bp = round(float(rate) * 100) if rate else -1
                if not 0 <= rate_bp <= 10000:
                    raise ValueError("Enter a rate between 0 and 100 percent.")
                country = request.form.get("country", "").strip().upper()
                if len(country) != 2 or not country.isalpha():
                    raise ValueError("Use a two-letter country code, like US.")
                shipping.upsert_tax_rate(
                    {
                        "country": country,
                        "region": request.form.get("region", "").strip()[:100],
                        "name": request.form.get("name", "Tax").strip()[:80] or "Tax",
                        "rate_bp": rate_bp,
                        "applies_to_shipping": forms.checkbox("applies_to_shipping"),
                    }
                )
                flash("Tax rate saved.", "success")
            else:
                countries = [
                    c.strip().upper()
                    for c in request.form.get("countries", "").split(",")
                    if c.strip()
                ]
                if any(len(c) != 2 or not c.isalpha() for c in countries):
                    raise ValueError("Countries must be two-letter codes separated by commas.")
                code = request.form.get("code", "").strip().lower()
                if not code or not code.replace("-", "").replace("_", "").isalnum():
                    raise ValueError("Use letters, numbers, - or _ for the code.")
                shipping.create_method(
                    {
                        "code": code[:40],
                        "name": request.form.get("name", code).strip()[:120] or code,
                        "base_rate": _parse_money(request.form.get("base_rate")) or 0,
                        "per_item_rate": _parse_money(request.form.get("per_item_rate")) or 0,
                        "free_over": _parse_money(request.form.get("free_over")),
                        "countries": countries,
                        "min_days": request.form.get("min_days", 2, type=int),
                        "max_days": request.form.get("max_days", 5, type=int),
                    }
                )
                flash("Shipping method created.", "success")
        except ValueError as err:
            flash(str(err), "error")
        except AppError as err:
            flash(err.message, "error")
        return redirect(url_for("admin.shipping_settings"))
    return render_template(
        "admin/shipping.html",
        methods=list(
            db.session.execute(select(ShippingMethod).order_by(ShippingMethod.code)).scalars()
        ),
        rates=list(
            db.session.execute(select(TaxRate).order_by(TaxRate.country, TaxRate.region)).scalars()
        ),
        section="shipping",
    )


@bp.post("/shipping/<int:method_id>/toggle")
@web_session.staff_required("shipping:write")
def shipping_toggle(method_id: int):
    method = db.session.get(ShippingMethod, method_id)
    if method is None:
        abort(404)
    shipping.update_method(method_id, {"is_active": not method.is_active})
    return redirect(url_for("admin.shipping_settings"))


@bp.post("/tax/<int:rate_id>/delete")
@web_session.staff_required("shipping:write")
def tax_delete(rate_id: int):
    try:
        shipping.delete_tax_rate(rate_id)
    except AppError as err:
        flash(err.message, "error")
    return redirect(url_for("admin.shipping_settings"))


# --- reviews and audit --------------------------------------------------------


@bp.get("/reviews")
@web_session.staff_required("reviews:moderate")
def review_list():
    status = request.args.get("status", "pending")
    if status not in {"pending", "approved", "rejected"}:
        status = "pending"
    rows, total = paginate(
        select(Review).where(Review.status == status).order_by(Review.id.desc()), _page(), PER_PAGE
    )
    names = (
        dict(
            db.session.execute(
                select(Product.id, Product.name).where(Product.id.in_([r.product_id for r in rows]))
            ).all()
        )
        if rows
        else {}
    )
    return render_template(
        "admin/reviews.html",
        reviews=rows,
        status=status,
        names=names,
        page=_page(),
        pages=_pages(total),
        section="reviews",
    )


@bp.post("/reviews/<int:review_id>/<decision>")
@web_session.staff_required("reviews:moderate")
def review_decide(review_id: int, decision: str):
    if decision not in {"approve", "reject"}:
        abort(404)
    try:
        reviews.moderate(review_id, decision == "approve", web_session.required_user().id)
    except AppError as err:
        flash(err.message, "error")
    return redirect(url_for("admin.review_list"))


@bp.get("/audit")
@web_session.staff_required("audit:read")
def audit_log():
    stmt = select(AuditLog).order_by(AuditLog.id.desc())
    action = request.args.get("action", "").strip()
    if action:
        stmt = stmt.where(AuditLog.action == action[:64])
    rows, total = paginate(stmt, _page(), 50)
    actors = (
        dict(
            db.session.execute(
                select(User.id, User.email).where(
                    User.id.in_({a.actor_id for a in rows if a.actor_id})
                )
            ).all()
        )
        if rows
        else {}
    )
    return render_template(
        "admin/audit.html",
        entries=rows,
        actors=actors,
        action=action,
        page=_page(),
        pages=max(1, -(-total // 50)),
        section="audit",
    )
