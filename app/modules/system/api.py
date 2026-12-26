"""Health checks and metrics."""

from __future__ import annotations

import logging

from flask import Blueprint, current_app, jsonify
from sqlalchemy import text

from app.common.observability import metrics_response
from app.extensions import db, limiter

bp = Blueprint("system", __name__)
logger = logging.getLogger(__name__)


@bp.get("/healthz")
@limiter.exempt
def liveness():
    return jsonify({"status": "ok"})


@bp.get("/readyz")
@limiter.exempt
def readiness():
    checks: dict[str, str] = {}
    try:
        db.session.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception:
        logger.exception("readiness_database_failed")
        checks["database"] = "error"
    try:
        import redis

        redis.Redis.from_url(current_app.config["REDIS_URL"], socket_timeout=2).ping()
        checks["redis"] = "ok"
    except Exception:
        logger.exception("readiness_redis_failed")
        checks["redis"] = "error"
    healthy = all(v == "ok" for v in checks.values())
    return jsonify({"status": "ok" if healthy else "degraded", "checks": checks}), (
        200 if healthy else 503
    )


@bp.get("/metrics")
@limiter.exempt
def metrics():
    return metrics_response()
