from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.common.pagination import PageQuery

SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
ProductStatus = Literal["draft", "active", "archived"]


class CategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    slug: str | None = Field(default=None, max_length=140, pattern=SLUG_PATTERN)
    parent_id: int | None = None
    description: str = Field(default="", max_length=5000)
    is_active: bool = True
    position: int = Field(default=0, ge=0, le=100_000)


class CategoryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    slug: str | None = Field(default=None, max_length=140, pattern=SLUG_PATTERN)
    parent_id: int | None = None
    description: str | None = Field(default=None, max_length=5000)
    is_active: bool | None = None
    position: int | None = Field(default=None, ge=0, le=100_000)


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    slug: str
    parent_id: int | None
    description: str
    is_active: bool
    position: int


class CategoryNode(BaseModel):
    id: int
    name: str
    slug: str
    children: list[CategoryNode] = []


class ProductIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    slug: str | None = Field(default=None, max_length=220, pattern=SLUG_PATTERN)
    description: str = Field(default="", max_length=20_000)
    brand: str = Field(default="", max_length=120)
    category_id: int | None = None
    status: ProductStatus = "draft"


class ProductUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    slug: str | None = Field(default=None, max_length=220, pattern=SLUG_PATTERN)
    description: str | None = Field(default=None, max_length=20_000)
    brand: str | None = Field(default=None, max_length=120)
    category_id: int | None = None
    status: ProductStatus | None = None


def _check_options(v: dict[str, str] | None) -> dict[str, str] | None:
    if v is None:
        return v
    if len(v) > 5:
        raise ValueError("at most 5 options")
    for key, value in v.items():
        if not (0 < len(key) <= 30 and 0 < len(value) <= 60):
            raise ValueError("option names must be 1-30 chars and values 1-60 chars")
    return v


class VariantIn(BaseModel):
    sku: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._\-]+$")
    name: str = Field(default="", max_length=200)
    options: dict[str, str] = Field(default_factory=dict)
    price: int = Field(ge=0, le=100_000_000, description="Minor units, e.g. cents")
    compare_at_price: int | None = Field(default=None, ge=0, le=100_000_000)
    sale_price: int | None = Field(default=None, ge=0, le=100_000_000)
    sale_starts_at: datetime | None = None
    sale_ends_at: datetime | None = None
    weight_grams: int = Field(default=0, ge=0, le=1_000_000)
    is_active: bool = True
    low_stock_threshold: int = Field(default=5, ge=0, le=100_000)

    _opts = field_validator("options")(_check_options)

    @model_validator(mode="after")
    def prices_consistent(self) -> VariantIn:
        if self.compare_at_price is not None and self.compare_at_price <= self.price:
            raise ValueError("compare_at_price must be greater than price")
        if self.sale_price is not None and self.sale_price >= self.price:
            raise ValueError("sale_price must be lower than price")
        if self.sale_starts_at and self.sale_ends_at and self.sale_ends_at <= self.sale_starts_at:
            raise ValueError("sale_ends_at must be after sale_starts_at")
        return self


class VariantUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    options: dict[str, str] | None = None
    price: int | None = Field(default=None, ge=0, le=100_000_000)
    compare_at_price: int | None = Field(default=None, ge=0, le=100_000_000)
    sale_price: int | None = Field(default=None, ge=0, le=100_000_000)
    sale_starts_at: datetime | None = None
    sale_ends_at: datetime | None = None
    weight_grams: int | None = Field(default=None, ge=0, le=1_000_000)
    is_active: bool | None = None

    _opts = field_validator("options")(_check_options)


class VariantOut(BaseModel):
    id: int
    sku: str
    name: str
    options: dict[str, str]
    price: int
    unit_price: int
    compare_at_price: int | None
    on_sale: bool
    in_stock: bool


class VariantAdminOut(VariantOut):
    sale_price: int | None
    sale_starts_at: datetime | None
    sale_ends_at: datetime | None
    weight_grams: int
    is_active: bool
    on_hand: int
    reserved: int


class ImageOut(BaseModel):
    id: int
    url: str
    alt_text: str
    width: int
    height: int
    variant_id: int | None
    position: int


class CategoryRef(BaseModel):
    id: int
    name: str
    slug: str


class RatingSummary(BaseModel):
    average: float | None
    count: int


class ProductListItem(BaseModel):
    id: int
    slug: str
    name: str
    brand: str
    price_from: int | None
    in_stock: bool
    image: ImageOut | None
    rating: RatingSummary


class ProductOut(BaseModel):
    id: int
    slug: str
    name: str
    description: str
    brand: str
    category: CategoryRef | None
    currency: str
    variants: list[VariantOut]
    images: list[ImageOut]
    rating: RatingSummary


class ProductAdminOut(BaseModel):
    id: int
    slug: str
    name: str
    description: str
    brand: str
    status: str
    category_id: int | None
    variants: list[VariantAdminOut]
    images: list[ImageOut]
    created_at: datetime
    updated_at: datetime


class ProductQuery(PageQuery):
    q: str | None = Field(default=None, max_length=200)
    category: str | None = Field(default=None, max_length=140, pattern=SLUG_PATTERN)
    brand: str | None = Field(default=None, max_length=120)
    min_price: int | None = Field(default=None, ge=0)
    max_price: int | None = Field(default=None, ge=0)
    in_stock: bool | None = None
    sort: Literal["relevance", "newest", "price_asc", "price_desc", "name"] = "newest"


class AdminProductQuery(PageQuery):
    q: str | None = Field(default=None, max_length=200)
    status: ProductStatus | None = None
