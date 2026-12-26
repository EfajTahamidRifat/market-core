"""Customer profile and address book logic. Every query is scoped to the owner, so one
customer can never read or change another customer's addresses."""

from __future__ import annotations

from sqlalchemy import func, select, update

from app.common.errors import BusinessRuleViolation, NotFound
from app.common.time import utcnow
from app.extensions import db
from app.modules.audit import service as audit
from app.modules.customers.models import Address, CustomerProfile
from app.modules.identity.models import User
from app.modules.identity.service import revoke_all_tokens

MAX_ADDRESSES = 20


def get_profile(user: User) -> CustomerProfile:
    profile = db.session.get(CustomerProfile, user.id)
    if profile is None:
        profile = CustomerProfile(user_id=user.id, phone="", marketing_opt_in=False)
        db.session.add(profile)
        db.session.flush()
    return profile


def update_profile(user: User, changes: dict) -> CustomerProfile:
    profile = get_profile(user)
    if changes.get("full_name") is not None:
        user.full_name = changes["full_name"].strip()
    if changes.get("phone") is not None:
        profile.phone = changes["phone"].strip()
    if changes.get("marketing_opt_in") is not None:
        if changes["marketing_opt_in"] and not profile.marketing_opt_in:
            profile.marketing_opt_in_at = utcnow()
        profile.marketing_opt_in = changes["marketing_opt_in"]
    db.session.commit()
    return profile


def list_addresses(user_id: int) -> list[Address]:
    return list(
        db.session.execute(
            select(Address)
            .where(Address.user_id == user_id)
            .order_by(Address.is_default.desc(), Address.id)
        ).scalars()
    )


def get_address(user_id: int, address_id: int) -> Address:
    address = db.session.execute(
        select(Address).where(Address.id == address_id, Address.user_id == user_id)
    ).scalar_one_or_none()
    if address is None:
        raise NotFound("Address not found")
    return address


def _clear_default(user_id: int) -> None:
    db.session.execute(
        update(Address)
        .where(Address.user_id == user_id, Address.is_default.is_(True))
        .values(is_default=False)
    )


def create_address(user_id: int, data: dict) -> Address:
    count = db.session.execute(
        select(func.count()).select_from(Address).where(Address.user_id == user_id)
    ).scalar_one()
    if count >= MAX_ADDRESSES:
        raise BusinessRuleViolation(f"You can save up to {MAX_ADDRESSES} addresses")
    if data.get("is_default") or count == 0:
        _clear_default(user_id)
        data["is_default"] = True
    address = Address(user_id=user_id, **data)
    db.session.add(address)
    db.session.commit()
    return address


def update_address(user_id: int, address_id: int, changes: dict) -> Address:
    address = get_address(user_id, address_id)
    if changes.get("is_default"):
        _clear_default(user_id)
    for key, value in changes.items():
        if value is not None:
            setattr(address, key, value)
    db.session.commit()
    return address


def delete_address(user_id: int, address_id: int) -> None:
    address = get_address(user_id, address_id)
    db.session.delete(address)
    db.session.commit()


def set_customer_active(user_id: int, active: bool) -> User:
    user = db.session.get(User, user_id)
    if user is None or user.is_staff:
        raise NotFound("Customer not found")
    user.is_active = active
    if not active:
        revoke_all_tokens(user.id)
    audit.record("customer.enabled" if active else "customer.disabled", "user", user.id)
    db.session.commit()
    return user
