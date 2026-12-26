"""Admin refund endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from flask import Blueprint
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.common.api import endpoint
from app.common.pagination import Page, PageQuery, paginate
from app.modules.identity.auth import current_user
from app.modules.refunds import service
from app.modules.refunds.models import Refund

bp = Blueprint("refunds", __name__, url_prefix="/api/v1/admin")
TAGS = ["Admin: Refunds"]


class RefundAdminOut(BaseModel):
    id: int
    order_id: int
    amount: int
    reason: str
    status: str
    restock: bool
    affects_order: bool
    provider_refund_id: str | None
    requested_by: int | None
    decided_by: int | None
    decision_note: str
    failure_reason: str | None
    created_at: datetime
    completed_at: datetime | None


class RefundQuery(PageQuery):
    status: Literal["requested", "rejected", "pending", "succeeded", "failed"] | None = None


class ApproveIn(BaseModel):
    restock: bool = False
    note: str = Field(default="", max_length=500)


class RejectIn(BaseModel):
    note: str = Field(min_length=3, max_length=500)


class IssueIn(BaseModel):
    amount: int = Field(gt=0)
    reason: str = Field(min_length=3, max_length=500)
    restock: bool = False


def _out(refund: Refund) -> RefundAdminOut:
    return RefundAdminOut.model_validate(refund, from_attributes=True)


@bp.get("/refunds")
@endpoint(
    "List refunds",
    tags=TAGS,
    query=RefundQuery,
    response=Page[RefundAdminOut],
    auth="refunds:write",
)
def list_refunds(query: RefundQuery):
    stmt = select(Refund).order_by(Refund.id.desc())
    if query.status:
        stmt = stmt.where(Refund.status == query.status)
    rows, total = paginate(stmt, query.page, query.per_page)
    return Page[RefundAdminOut](
        items=[_out(r) for r in rows], page=query.page, per_page=query.per_page, total=total
    )


@bp.post("/refunds/<int:refund_id>/approve")
@endpoint(
    "Approve a refund request and send it to the provider",
    tags=TAGS,
    body=ApproveIn,
    response=RefundAdminOut,
    auth="refunds:write",
)
def approve(refund_id: int, body: ApproveIn):
    return _out(service.approve(refund_id, current_user().id, body.restock, body.note))


@bp.post("/refunds/<int:refund_id>/reject")
@endpoint(
    "Reject a refund request",
    tags=TAGS,
    body=RejectIn,
    response=RefundAdminOut,
    auth="refunds:write",
)
def reject(refund_id: int, body: RejectIn):
    return _out(service.reject(refund_id, current_user().id, body.note))


@bp.post("/orders/<int:order_id>/refunds")
@endpoint(
    "Issue a refund for an order",
    tags=TAGS,
    body=IssueIn,
    response=RefundAdminOut,
    status=201,
    auth="refunds:write",
)
def issue(order_id: int, body: IssueIn):
    return _out(service.issue(order_id, body.amount, body.reason, body.restock, current_user().id))
