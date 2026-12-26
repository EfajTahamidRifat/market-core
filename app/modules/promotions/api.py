"""Coupon and campaign management, plus a public coupon check."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from flask import Blueprint
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from app.common.api import endpoint
from app.common.pagination import Page, PageQuery, paginate
from app.extensions import limiter
from app.modules.identity.auth import load_current_user
from app.modules.promotions import service
from app.modules.promotions.models import Campaign, Coupon

bp = Blueprint("promotions", __name__, url_prefix="/api/v1")
ADMIN_TAGS = ["Admin: Promotions"]


class CouponIn(BaseModel):
    code: str = Field(min_length=3, max_length=40, pattern=r"^[A-Za-z0-9_\-]+$")
    campaign_id: int | None = None
    description: str = Field(default="", max_length=255)
    kind: Literal["percent", "fixed", "free_shipping"]
    value: int = Field(default=0, ge=0, le=100_000_000)
    max_discount: int | None = Field(default=None, ge=0)
    min_subtotal: int = Field(default=0, ge=0)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    usage_limit: int | None = Field(default=None, gt=0)
    per_customer_limit: int = Field(default=1, gt=0, le=1000)
    is_active: bool = True

    @model_validator(mode="after")
    def check(self) -> CouponIn:
        if self.kind == "percent" and not 1 <= self.value <= 100:
            raise ValueError("percent coupons need a value from 1 to 100")
        if self.kind == "fixed" and self.value <= 0:
            raise ValueError("fixed coupons need a positive value")
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be after starts_at")
        return self


class CouponUpdate(BaseModel):
    description: str | None = Field(default=None, max_length=255)
    value: int | None = Field(default=None, ge=0, le=100_000_000)
    max_discount: int | None = Field(default=None, ge=0)
    min_subtotal: int | None = Field(default=None, ge=0)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    usage_limit: int | None = Field(default=None, gt=0)
    per_customer_limit: int | None = Field(default=None, gt=0, le=1000)
    is_active: bool | None = None


class CouponOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    code: str
    campaign_id: int | None
    description: str
    kind: str
    value: int
    max_discount: int | None
    min_subtotal: int
    starts_at: datetime | None
    ends_at: datetime | None
    usage_limit: int | None
    per_customer_limit: int
    times_redeemed: int
    is_active: bool


class CampaignIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    is_active: bool = True


class CampaignUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    is_active: bool | None = None


class CampaignOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    description: str
    starts_at: datetime | None
    ends_at: datetime | None
    is_active: bool


class CouponCheckIn(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    subtotal: int = Field(ge=0)


class CouponCheckOut(BaseModel):
    code: str
    discount: int
    free_shipping: bool


@bp.post("/coupons/check")
@limiter.limit("30 per minute")
@endpoint(
    "Check a coupon against a subtotal",
    tags=["Promotions"],
    body=CouponCheckIn,
    response=CouponCheckOut,
)
def check_coupon(body: CouponCheckIn):
    user = load_current_user()
    discount = service.quote_discount(body.code, body.subtotal, user.id if user else None)
    if discount.coupon is None:
        raise service.CouponInvalid("This coupon code is not valid")
    return CouponCheckOut(
        code=discount.coupon.code, discount=discount.amount, free_shipping=discount.free_shipping
    )


@bp.get("/admin/coupons")
@endpoint(
    "List coupons",
    tags=ADMIN_TAGS,
    query=PageQuery,
    response=Page[CouponOut],
    auth="promotions:write",
)
def list_coupons(query: PageQuery):
    rows, total = paginate(select(Coupon).order_by(Coupon.id.desc()), query.page, query.per_page)
    return Page[CouponOut](
        items=[CouponOut.model_validate(c) for c in rows],
        page=query.page,
        per_page=query.per_page,
        total=total,
    )


@bp.post("/admin/coupons")
@endpoint(
    "Create a coupon",
    tags=ADMIN_TAGS,
    body=CouponIn,
    response=CouponOut,
    status=201,
    auth="promotions:write",
)
def create_coupon(body: CouponIn):
    return CouponOut.model_validate(service.create_coupon(body.model_dump()))


@bp.patch("/admin/coupons/<int:coupon_id>")
@endpoint(
    "Update a coupon",
    tags=ADMIN_TAGS,
    body=CouponUpdate,
    response=CouponOut,
    auth="promotions:write",
)
def update_coupon(coupon_id: int, body: CouponUpdate):
    return CouponOut.model_validate(
        service.update_coupon(coupon_id, body.model_dump(exclude_unset=True))
    )


@bp.get("/admin/campaigns")
@endpoint("List campaigns", tags=ADMIN_TAGS, response=list[CampaignOut], auth="promotions:write")
def list_campaigns():
    from app.extensions import db

    rows = db.session.execute(select(Campaign).order_by(Campaign.id.desc())).scalars()
    return [CampaignOut.model_validate(c).model_dump(mode="json") for c in rows]


@bp.post("/admin/campaigns")
@endpoint(
    "Create a campaign",
    tags=ADMIN_TAGS,
    body=CampaignIn,
    response=CampaignOut,
    status=201,
    auth="promotions:write",
)
def create_campaign(body: CampaignIn):
    return CampaignOut.model_validate(service.create_campaign(body.model_dump()))


@bp.patch("/admin/campaigns/<int:campaign_id>")
@endpoint(
    "Update a campaign",
    tags=ADMIN_TAGS,
    body=CampaignUpdate,
    response=CampaignOut,
    auth="promotions:write",
)
def update_campaign(campaign_id: int, body: CampaignUpdate):
    return CampaignOut.model_validate(
        service.update_campaign(campaign_id, body.model_dump(exclude_unset=True))
    )
