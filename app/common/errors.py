"""Error types and the JSON error format used by every endpoint.

All errors are returned as {"error": {"code": str, "message": str, "details": any}}.
"""

from __future__ import annotations

import logging
from typing import Any

from flask import Flask, jsonify
from pydantic import ValidationError as PydanticValidationError
from werkzeug.exceptions import HTTPException

logger = logging.getLogger(__name__)


class AppError(Exception):
    status_code = 400
    code = "bad_request"

    def __init__(self, message: str, *, code: str | None = None, details: Any = None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        self.details = details


class ValidationFailed(AppError):
    status_code = 422
    code = "validation_error"


class NotFound(AppError):
    status_code = 404
    code = "not_found"


class Unauthorized(AppError):
    status_code = 401
    code = "unauthorized"


class Forbidden(AppError):
    status_code = 403
    code = "forbidden"


class Conflict(AppError):
    status_code = 409
    code = "conflict"


class BusinessRuleViolation(AppError):
    status_code = 422
    code = "business_rule_violation"


class ServiceUnavailable(AppError):
    status_code = 503
    code = "service_unavailable"


WEB_BLUEPRINTS = {"shop", "account", "checkout", "admin"}


def _wants_html() -> bool:
    from flask import request

    return request.blueprint in WEB_BLUEPRINTS or (
        request.blueprint is None and not request.path.startswith(("/api/", "/healthz", "/readyz"))
    )


def _html_error(status: int, message: str):
    from flask import render_template

    return render_template("errors/error.html", status=status, message=message), status


def error_body(code: str, message: str, details: Any = None) -> dict:
    return {"error": {"code": code, "message": message, "details": details}}


def _rollback() -> None:
    """Discard unsaved changes so a failed request never leaks into the next one."""
    from app.extensions import db

    try:
        db.session.rollback()
    except Exception:
        logger.exception("rollback_failed")


def register_error_handlers(app: Flask) -> None:
    @app.errorhandler(AppError)
    def handle_app_error(err: AppError):
        _rollback()
        if _wants_html():
            return _html_error(err.status_code, err.message)
        return jsonify(error_body(err.code, err.message, err.details)), err.status_code

    @app.errorhandler(PydanticValidationError)
    def handle_validation(err: PydanticValidationError):
        _rollback()
        details = [
            {"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]}
            for e in err.errors(include_url=False, include_input=False)
        ]
        return jsonify(error_body("validation_error", "Invalid request", details)), 422

    @app.errorhandler(HTTPException)
    def handle_http(err: HTTPException):
        if _wants_html():
            return _html_error(err.code or 500, err.description or err.name)
        code = (err.name or "error").lower().replace(" ", "_")
        return jsonify(error_body(code, err.description or err.name)), err.code or 500

    @app.errorhandler(Exception)
    def handle_unexpected(err: Exception):
        logger.exception("unhandled_error")
        _rollback()
        if _wants_html():
            return _html_error(500, "Something went wrong on our side. Please try again.")
        return jsonify(error_body("internal_error", "An unexpected error occurred")), 500
