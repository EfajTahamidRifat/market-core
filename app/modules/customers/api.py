"""Customer self-service and admin customer endpoints."""

from __future__ import annotations

from flask import Blueprint
from sqlalchemy import func, or_, select

from app.common.api import USER, endpoint
from app.common.errors import NotFound
from app.common.pagination import Page, paginate
from app.extensions import db
from app.modules.customers import service
from app.modules.customers.schemas import (
    AddressIn,
    AddressOut,
    AddressUpdate,
    CustomerAdminOut,
    CustomerQuery,
    ProfileOut,
    ProfileUpdate,
)
from app.modules.identity.auth import current_user
from app.modules.identity.models import User

bp = Blueprint("customers", __name__, url_prefix="/api/v1")
TAGS = ["Customer account"]
ADMIN_TAGS = ["Admin: Customers"]


def _profile_out(user: User) -> ProfileOut:
    profile = service.get_profile(user)
    return ProfileOut(
        email=user.email,
        full_name=user.full_name,
        phone=profile.phone,
        marketing_opt_in=profile.marketing_opt_in,
    )


@bp.get("/me/profile")
@endpoint("Get my profile", tags=TAGS, response=ProfileOut, auth=USER)
def get_profile():
    out = _profile_out(current_user())
    db.session.commit()
    return out


@bp.patch("/me/profile")
@endpoint("Update my profile", tags=TAGS, body=ProfileUpdate, response=ProfileOut, auth=USER)
def update_profile(body: ProfileUpdate):
    user = current_user()
    service.update_profile(user, body.model_dump(exclude_unset=True))
    return _profile_out(user)


@bp.get("/me/addresses")
@endpoint("List my addresses", tags=TAGS, response=list[AddressOut], auth=USER)
def list_addresses():
    return [
        AddressOut.model_validate(a).model_dump() for a in service.list_addresses(current_user().id)
    ]


@bp.post("/me/addresses")
@endpoint("Add an address", tags=TAGS, body=AddressIn, response=AddressOut, status=201, auth=USER)
def create_address(body: AddressIn):
    return AddressOut.model_validate(service.create_address(current_user().id, body.model_dump()))


@bp.patch("/me/addresses/<int:address_id>")
@endpoint("Update an address", tags=TAGS, body=AddressUpdate, response=AddressOut, auth=USER)
def update_address(address_id: int, body: AddressUpdate):
    address = service.update_address(
        current_user().id, address_id, body.model_dump(exclude_unset=True)
    )
    return AddressOut.model_validate(address)


@bp.delete("/me/addresses/<int:address_id>")
@endpoint("Delete an address", tags=TAGS, status=204, auth=USER)
def delete_address(address_id: int):
    service.delete_address(current_user().id, address_id)


def _customer_out(user: User, order_count: int = 0) -> CustomerAdminOut:
    return CustomerAdminOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
        email_verified=user.email_verified,
        created_at=user.created_at,
        last_login_at=user.last_login_at,
        order_count=order_count,
    )


@bp.get("/admin/customers")
@endpoint(
    "Search customers",
    tags=ADMIN_TAGS,
    query=CustomerQuery,
    response=Page[CustomerAdminOut],
    auth="customers:read",
)
def admin_list_customers(query: CustomerQuery):
    stmt = select(User).where(User.is_staff.is_(False)).order_by(User.id.desc())
    if query.q:
        like = f"%{query.q.strip().lower()}%"
        stmt = stmt.where(
            or_(func.lower(User.email).like(like), func.lower(User.full_name).like(like))
        )
    rows, total = paginate(stmt, query.page, query.per_page)
    return Page[CustomerAdminOut](
        items=[_customer_out(u) for u in rows],
        page=query.page,
        per_page=query.per_page,
        total=total,
    )


@bp.get("/admin/customers/<int:user_id>")
@endpoint("Get a customer", tags=ADMIN_TAGS, response=CustomerAdminOut, auth="customers:read")
def admin_get_customer(user_id: int):
    from app.modules.orders.models import Order

    user = db.session.get(User, user_id)
    if user is None or user.is_staff:
        raise NotFound("Customer not found")
    count = db.session.execute(
        select(func.count()).select_from(Order).where(Order.user_id == user.id)
    ).scalar_one()
    return _customer_out(user, count)


@bp.post("/admin/customers/<int:user_id>/disable")
@endpoint(
    "Disable a customer account", tags=ADMIN_TAGS, response=CustomerAdminOut, auth="customers:write"
)
def admin_disable_customer(user_id: int):
    return _customer_out(service.set_customer_active(user_id, False))


@bp.post("/admin/customers/<int:user_id>/enable")
@endpoint(
    "Enable a customer account", tags=ADMIN_TAGS, response=CustomerAdminOut, auth="customers:write"
)
def admin_enable_customer(user_id: int):
    return _customer_out(service.set_customer_active(user_id, True))
