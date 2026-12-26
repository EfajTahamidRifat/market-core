"""Shipping methods and tax rates."""

from __future__ import annotations

from flask import Blueprint
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select

from app.common.api import endpoint
from app.extensions import db
from app.modules.shipping import service
from app.modules.shipping.models import ShippingMethod, TaxRate

bp = Blueprint("shipping", __name__, url_prefix="/api/v1")
ADMIN_TAGS = ["Admin: Shipping and tax"]


def _iso_list(v: list[str] | None) -> list[str] | None:
    if v is None:
        return v
    out = []
    for c in v:
        if len(c) != 2 or not c.isalpha():
            raise ValueError("countries must be ISO 3166-1 alpha-2 codes")
        out.append(c.upper())
    return out


class MethodOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    code: str
    name: str
    base_rate: int
    per_item_rate: int
    free_over: int | None
    countries: list[str]
    min_days: int
    max_days: int
    is_active: bool


class MethodIn(BaseModel):
    code: str = Field(min_length=1, max_length=40, pattern=r"^[a-z0-9_\-]+$")
    name: str = Field(min_length=1, max_length=120)
    base_rate: int = Field(ge=0, le=10_000_000)
    per_item_rate: int = Field(default=0, ge=0, le=10_000_000)
    free_over: int | None = Field(default=None, ge=0)
    countries: list[str] = Field(default_factory=list, max_length=250)
    min_days: int = Field(default=1, ge=0, le=365)
    max_days: int = Field(default=7, ge=0, le=365)
    is_active: bool = True

    _c = field_validator("countries")(_iso_list)


class MethodUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    base_rate: int | None = Field(default=None, ge=0, le=10_000_000)
    per_item_rate: int | None = Field(default=None, ge=0, le=10_000_000)
    free_over: int | None = Field(default=None, ge=0)
    countries: list[str] | None = Field(default=None, max_length=250)
    min_days: int | None = Field(default=None, ge=0, le=365)
    max_days: int | None = Field(default=None, ge=0, le=365)
    is_active: bool | None = None

    _c = field_validator("countries")(_iso_list)


class CountryQuery(BaseModel):
    country: str = Field(min_length=2, max_length=2)


class TaxRateIn(BaseModel):
    country: str = Field(min_length=2, max_length=2, pattern=r"^[A-Za-z]{2}$")
    region: str = Field(default="", max_length=100)
    name: str = Field(min_length=1, max_length=80)
    rate_bp: int = Field(ge=0, le=10000, description="Basis points: 750 = 7.5%")
    applies_to_shipping: bool = False


class TaxRateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    country: str
    region: str
    name: str
    rate_bp: int
    applies_to_shipping: bool


@bp.get("/shipping-methods")
@endpoint(
    "Shipping methods available for a country",
    tags=["Shipping"],
    query=CountryQuery,
    response=list[MethodOut],
)
def methods_for_country(query: CountryQuery):
    return [
        MethodOut.model_validate(m).model_dump() for m in service.methods_for_country(query.country)
    ]


@bp.get("/admin/shipping-methods")
@endpoint(
    "List all shipping methods", tags=ADMIN_TAGS, response=list[MethodOut], auth="shipping:write"
)
def admin_methods():
    rows = db.session.execute(select(ShippingMethod).order_by(ShippingMethod.code)).scalars()
    return [MethodOut.model_validate(m).model_dump() for m in rows]


@bp.post("/admin/shipping-methods")
@endpoint(
    "Create a shipping method",
    tags=ADMIN_TAGS,
    body=MethodIn,
    response=MethodOut,
    status=201,
    auth="shipping:write",
)
def admin_create_method(body: MethodIn):
    return MethodOut.model_validate(service.create_method(body.model_dump()))


@bp.patch("/admin/shipping-methods/<int:method_id>")
@endpoint(
    "Update a shipping method",
    tags=ADMIN_TAGS,
    body=MethodUpdate,
    response=MethodOut,
    auth="shipping:write",
)
def admin_update_method(method_id: int, body: MethodUpdate):
    return MethodOut.model_validate(
        service.update_method(method_id, body.model_dump(exclude_unset=True))
    )


@bp.get("/admin/tax-rates")
@endpoint("List tax rates", tags=ADMIN_TAGS, response=list[TaxRateOut], auth="shipping:write")
def admin_tax_rates():
    rows = db.session.execute(select(TaxRate).order_by(TaxRate.country, TaxRate.region)).scalars()
    return [TaxRateOut.model_validate(r).model_dump() for r in rows]


@bp.put("/admin/tax-rates")
@endpoint(
    "Create or update the tax rate for a country or region",
    tags=ADMIN_TAGS,
    body=TaxRateIn,
    response=TaxRateOut,
    auth="shipping:write",
)
def admin_put_tax_rate(body: TaxRateIn):
    return TaxRateOut.model_validate(service.upsert_tax_rate(body.model_dump()))


@bp.delete("/admin/tax-rates/<int:rate_id>")
@endpoint("Delete a tax rate", tags=ADMIN_TAGS, status=204, auth="shipping:write")
def admin_delete_tax_rate(rate_id: int):
    service.delete_tax_rate(rate_id)
