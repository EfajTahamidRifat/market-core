"""Coupon validation, discount calculation and usage accounting."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select, update

from app.common.errors import BusinessRuleViolation, Conflict, NotFound
from app.common.time import utcnow
from app.extensions import db
from app.modules.audit import service as audit
from app.modules.promotions.models import Campaign, Coupon, CouponRedemption


class CouponInvalid(BusinessRuleViolation):
    code = "coupon_invalid"


@dataclass
class Discount:
    coupon: Coupon | None
    amount: int
    free_shipping: bool = False


def normalize_code(code: str) -> str:
    return code.strip().upper()


def find_coupon(code: str) -> Coupon | None:
    return db.session.execute(
        select(Coupon).where(Coupon.code == normalize_code(code))
    ).scalar_one_or_none()


def _customer_uses(coupon_id: int, user_id: int | None) -> int:
    if user_id is None:
        return 0
    return db.session.execute(
        select(func.count())
        .select_from(CouponRedemption)
        .where(
            CouponRedemption.coupon_id == coupon_id,
            CouponRedemption.user_id == user_id,
            CouponRedemption.status.in_(("reserved", "redeemed")),
        )
    ).scalar_one()


def validate(coupon: Coupon | None, subtotal: int, user_id: int | None) -> Coupon:
    now = utcnow()
    if coupon is None or not coupon.is_active:
        raise CouponInvalid("This coupon code is not valid")
    if coupon.starts_at and coupon.starts_at > now:
        raise CouponInvalid("This coupon is not active yet")
    if coupon.ends_at and coupon.ends_at <= now:
        raise CouponInvalid("This coupon has expired")
    if coupon.campaign_id is not None:
        campaign = db.session.get(Campaign, coupon.campaign_id)
        if (
            campaign is None
            or not campaign.is_active
            or (campaign.starts_at and campaign.starts_at > now)
            or (campaign.ends_at and campaign.ends_at <= now)
        ):
            raise CouponInvalid("This promotion is not running")
    if subtotal < coupon.min_subtotal:
        raise CouponInvalid(
            "Your order does not reach this coupon's minimum amount",
            details={"min_subtotal": coupon.min_subtotal},
        )
    if coupon.usage_limit is not None and coupon.times_redeemed >= coupon.usage_limit:
        raise CouponInvalid("This coupon has been fully used")
    if _customer_uses(coupon.id, user_id) >= coupon.per_customer_limit:
        raise CouponInvalid("You have already used this coupon")
    return coupon


def compute_discount(coupon: Coupon, subtotal: int) -> Discount:
    if coupon.kind == "free_shipping":
        return Discount(coupon, 0, free_shipping=True)
    if coupon.kind == "percent":
        amount = (subtotal * coupon.value + 50) // 100
        if coupon.max_discount is not None:
            amount = min(amount, coupon.max_discount)
    else:
        amount = coupon.value
    return Discount(coupon, min(amount, subtotal))


def quote_discount(code: str | None, subtotal: int, user_id: int | None) -> Discount:
    if not code:
        return Discount(None, 0)
    coupon = validate(find_coupon(code), subtotal, user_id)
    return compute_discount(coupon, subtotal)


def reserve_use(code: str, subtotal: int, user_id: int | None, order_id: int) -> Discount:
    """Lock the coupon row, re-validate and count the use, inside the caller's transaction.

    The row lock serialises concurrent checkouts using the same coupon, so a usage
    limit cannot be exceeded.
    """
    coupon = db.session.execute(
        select(Coupon).where(Coupon.code == normalize_code(code)).with_for_update()
    ).scalar_one_or_none()
    coupon = validate(coupon, subtotal, user_id)
    discount = compute_discount(coupon, subtotal)
    coupon.times_redeemed += 1
    db.session.add(
        CouponRedemption(
            coupon_id=coupon.id, order_id=order_id, user_id=user_id, amount=discount.amount
        )
    )
    return discount


def release_use(order_id: int) -> None:
    redemption = db.session.execute(
        select(CouponRedemption)
        .where(CouponRedemption.order_id == order_id, CouponRedemption.status == "reserved")
        .with_for_update()
    ).scalar_one_or_none()
    if redemption is None:
        return
    redemption.status = "released"
    db.session.execute(
        update(Coupon)
        .where(Coupon.id == redemption.coupon_id, Coupon.times_redeemed > 0)
        .values(times_redeemed=Coupon.times_redeemed - 1)
    )


def confirm_use(order_id: int) -> None:
    """Mark the use as final when the order is paid. A use that was released because the
    order expired is counted again, since the customer paid the discounted price."""
    redemption = db.session.execute(
        select(CouponRedemption).where(CouponRedemption.order_id == order_id).with_for_update()
    ).scalar_one_or_none()
    if redemption is None or redemption.status == "redeemed":
        return
    if redemption.status == "released":
        db.session.execute(
            update(Coupon)
            .where(Coupon.id == redemption.coupon_id)
            .values(times_redeemed=Coupon.times_redeemed + 1)
        )
    redemption.status = "redeemed"


# --- admin -------------------------------------------------------------------


def create_coupon(data: dict) -> Coupon:
    data["code"] = normalize_code(data["code"])
    if find_coupon(data["code"]) is not None:
        raise Conflict("A coupon with this code exists", code="code_taken")
    if (
        data.get("campaign_id") is not None
        and db.session.get(Campaign, data["campaign_id"]) is None
    ):
        raise NotFound("Campaign not found")
    coupon = Coupon(**data)
    db.session.add(coupon)
    db.session.flush()
    audit.record("coupon.created", "coupon", coupon.id, {"code": coupon.code, "kind": coupon.kind})
    db.session.commit()
    return coupon


def update_coupon(coupon_id: int, changes: dict) -> Coupon:
    coupon = db.session.get(Coupon, coupon_id)
    if coupon is None:
        raise NotFound("Coupon not found")
    for key, value in changes.items():
        if value is not None or key in {"max_discount", "starts_at", "ends_at", "usage_limit"}:
            setattr(coupon, key, value)
    if coupon.kind == "percent" and coupon.value > 100:
        raise BusinessRuleViolation("A percent coupon cannot exceed 100")
    audit.record("coupon.updated", "coupon", coupon.id, {k: str(v) for k, v in changes.items()})
    db.session.commit()
    return coupon


def create_campaign(data: dict) -> Campaign:
    campaign = Campaign(**data)
    db.session.add(campaign)
    db.session.flush()
    audit.record("campaign.created", "campaign", campaign.id, {"name": campaign.name})
    db.session.commit()
    return campaign


def update_campaign(campaign_id: int, changes: dict) -> Campaign:
    campaign = db.session.get(Campaign, campaign_id)
    if campaign is None:
        raise NotFound("Campaign not found")
    for key, value in changes.items():
        if value is not None or key in {"starts_at", "ends_at"}:
            setattr(campaign, key, value)
    audit.record(
        "campaign.updated", "campaign", campaign.id, {k: str(v) for k, v in changes.items()}
    )
    db.session.commit()
    return campaign
