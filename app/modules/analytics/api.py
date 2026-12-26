"""Admin analytics and the audit log."""

from __future__ import annotations

from datetime import datetime, timedelta

from flask import Blueprint, current_app
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from app.common.api import endpoint
from app.common.pagination import Page, PageQuery, paginate
from app.common.time import utcnow
from app.modules.analytics import service
from app.modules.audit.models import AuditLog

bp = Blueprint("analytics", __name__, url_prefix="/api/v1/admin")
MAX_RANGE = timedelta(days=366)


class RangeQuery(BaseModel):
    start: datetime | None = None
    end: datetime | None = None
    limit: int = Field(default=10, ge=1, le=50)

    @model_validator(mode="after")
    def defaults(self) -> RangeQuery:
        self.end = self.end or utcnow()
        self.start = self.start or self.end - timedelta(days=30)
        if self.start >= self.end:
            raise ValueError("start must be before end")
        if self.end - self.start > MAX_RANGE:
            raise ValueError("range can be at most 366 days")
        return self


def _range(query: RangeQuery) -> tuple[datetime, datetime]:
    if query.start is None or query.end is None:  # filled in by the model validator
        raise ValueError("date range missing")
    return query.start, query.end


class AuditQuery(PageQuery):
    action: str | None = Field(default=None, max_length=64)
    entity_type: str | None = Field(default=None, max_length=64)
    entity_id: str | None = Field(default=None, max_length=64)
    actor_id: int | None = None


class AuditOut(BaseModel):
    id: int
    actor_id: int | None
    action: str
    entity_type: str
    entity_id: str
    changes: dict
    ip_address: str | None
    request_id: str | None
    created_at: datetime


@bp.get("/analytics/summary")
@endpoint(
    "Sales summary for a date range",
    tags=["Admin: Analytics"],
    query=RangeQuery,
    response=dict,
    auth="analytics:read",
)
def summary(query: RangeQuery):
    start, end = _range(query)
    return {
        "currency": current_app.config["STORE_CURRENCY"],
        "start": start.isoformat(),
        "end": end.isoformat(),
        **service.summary(start, end),
        "orders_by_status": service.status_counts(),
        "low_stock_variants": service.low_stock_count(),
    }


@bp.get("/analytics/daily")
@endpoint(
    "Orders and revenue per day (UTC)",
    tags=["Admin: Analytics"],
    query=RangeQuery,
    response=list[dict],
    auth="analytics:read",
)
def daily(query: RangeQuery):
    start, end = _range(query)
    return service.daily(start, end)


@bp.get("/analytics/top-products")
@endpoint(
    "Best-selling products by revenue",
    tags=["Admin: Analytics"],
    query=RangeQuery,
    response=list[dict],
    auth="analytics:read",
)
def top_products(query: RangeQuery):
    start, end = _range(query)
    return service.top_products(start, end, query.limit)


@bp.get("/audit-logs")
@endpoint(
    "Audit log of staff and security actions",
    tags=["Admin: Audit"],
    query=AuditQuery,
    response=Page[AuditOut],
    auth="audit:read",
)
def audit_logs(query: AuditQuery):
    stmt = select(AuditLog).order_by(AuditLog.id.desc())
    if query.action:
        stmt = stmt.where(AuditLog.action == query.action)
    if query.entity_type:
        stmt = stmt.where(AuditLog.entity_type == query.entity_type)
    if query.entity_id:
        stmt = stmt.where(AuditLog.entity_id == query.entity_id)
    if query.actor_id:
        stmt = stmt.where(AuditLog.actor_id == query.actor_id)
    rows, total = paginate(stmt, query.page, query.per_page)
    return Page[AuditOut](
        items=[AuditOut.model_validate(a, from_attributes=True) for a in rows],
        page=query.page,
        per_page=query.per_page,
        total=total,
    )
