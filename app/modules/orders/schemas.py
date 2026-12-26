from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.common.pagination import PageQuery
from app.modules.orders.state import ORDER_STATUSES


class OrderItemOut(BaseModel):
    product_id: int | None
    variant_id: int | None
    product_name: str
    variant_name: str
    sku: str
    options: dict[str, str]
    unit_price: int
    quantity: int
    line_total: int


class ShipmentOut(BaseModel):
    carrier: str
    tracking_number: str
    tracking_url: str
    status: str
    shipped_at: datetime
    delivered_at: datetime | None


class StatusChangeOut(BaseModel):
    from_status: str | None
    to_status: str
    note: str
    created_at: datetime


class OrderSummaryOut(BaseModel):
    number: str
    status: str
    currency: str
    grand_total: int
    item_count: int
    created_at: datetime


class OrderOut(BaseModel):
    number: str
    status: str
    currency: str
    subtotal: int
    discount_total: int
    shipping_total: int
    tax_total: int
    grand_total: int
    refunded_total: int
    coupon_code: str | None
    shipping_method: str
    shipping_address: dict
    customer_note: str
    items: list[OrderItemOut]
    shipments: list[ShipmentOut]
    history: list[StatusChangeOut]
    created_at: datetime
    paid_at: datetime | None
    cancelled_at: datetime | None
    cancel_reason: str | None


class OrderAdminOut(OrderOut):
    id: int
    user_id: int | None
    email: str


class CheckoutIn(BaseModel):
    address_id: int
    shipping_method: str = Field(min_length=1, max_length=40)
    coupon_code: str | None = Field(default=None, max_length=40)
    note: str | None = Field(default=None, max_length=500)
    expected_total: int | None = Field(
        default=None,
        ge=0,
        description="Total the customer saw. If it differs from the server total, checkout "
        "stops with price_changed. It is never used as the charge amount.",
    )


class CheckoutOut(BaseModel):
    order: OrderOut
    payment_client_secret: str | None
    replayed: bool


class PaymentStatusOut(BaseModel):
    order_status: str
    payment_status: str | None
    amount: int
    currency: str
    client_secret: str | None


class RefundRequestIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)
    amount: int | None = Field(default=None, gt=0)


class RefundOut(BaseModel):
    id: int
    amount: int
    reason: str
    status: str
    created_at: datetime
    completed_at: datetime | None


class AdminOrderQuery(PageQuery):
    status: Literal[tuple(ORDER_STATUSES)] | None = None  # type: ignore[valid-type]
    q: str | None = Field(default=None, max_length=254)
    created_from: datetime | None = None
    created_to: datetime | None = None


class ShipIn(BaseModel):
    carrier: str = Field(min_length=1, max_length=60)
    tracking_number: str = Field(min_length=1, max_length=100)
    tracking_url: str = Field(default="", max_length=500, pattern=r"^(https://.*)?$")


class AdminCancelIn(BaseModel):
    reason: str = Field(min_length=3, max_length=255)
    restock: bool = True
