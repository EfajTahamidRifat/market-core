"""Serves the generated OpenAPI document."""

from flask import Blueprint, current_app, jsonify

from app.extensions import limiter
from app.modules.docs.openapi import build_spec

bp = Blueprint("docs", __name__)


@bp.get("/api/v1/openapi.json")
@limiter.exempt
def openapi():
    if "openapi_spec" not in current_app.extensions:
        current_app.extensions["openapi_spec"] = build_spec(current_app)
    return jsonify(current_app.extensions["openapi_spec"])
