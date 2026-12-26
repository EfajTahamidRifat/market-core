"""The `endpoint` decorator: authentication, request validation, response rendering
and OpenAPI metadata in one place, so every route behaves the same way."""

from __future__ import annotations

import functools
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from flask import Response, jsonify, request
from pydantic import BaseModel

from app.common.errors import ValidationFailed

PUBLIC = None
USER = "user"


@dataclass
class EndpointMeta:
    summary: str
    tags: list[str]
    body: type[BaseModel] | None = None
    query: type[BaseModel] | None = None
    response: Any = None
    status: int = 200
    auth: str | None = None
    extra_responses: dict[int, str] = field(default_factory=dict)
    multipart: dict[str, str] | None = None


def _parse_body(model: type[BaseModel]) -> BaseModel:
    if not request.is_json:
        raise ValidationFailed("Request body must be JSON", code="invalid_content_type")
    data = request.get_json(silent=True)
    if data is None:
        raise ValidationFailed("Malformed JSON body", code="invalid_json")
    return model.model_validate(data)


def _parse_query(model: type[BaseModel]) -> BaseModel:
    raw: dict[str, Any] = {}
    for key in request.args:
        values = request.args.getlist(key)
        raw[key] = values if len(values) > 1 else values[0]
    return model.model_validate(raw)


def _render(result: Any, status: int) -> Response | tuple[Response, int]:
    if isinstance(result, Response | tuple):
        return result  # type: ignore[return-value]
    if result is None:
        return Response(status=204)
    if isinstance(result, BaseModel):
        return jsonify(result.model_dump(mode="json")), status
    return jsonify(result), status


def endpoint(
    summary: str,
    *,
    tags: list[str],
    body: type[BaseModel] | None = None,
    query: type[BaseModel] | None = None,
    response: Any = None,
    status: int = 200,
    auth: str | None = PUBLIC,
    extra_responses: dict[int, str] | None = None,
    multipart: dict[str, str] | None = None,
) -> Callable:
    """Decorate a Flask view.

    auth: None for public, "user" for any signed-in user, or a permission name such as
    "orders:write" that the signed-in user must hold.
    """
    meta = EndpointMeta(
        summary=summary,
        tags=tags,
        body=body,
        query=query,
        response=response,
        status=status,
        auth=auth,
        extra_responses=extra_responses or {},
        multipart=multipart,
    )

    def decorator(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any):
            if auth is not None:
                from app.modules.identity.auth import enforce_auth

                enforce_auth(auth)
            if body is not None:
                kwargs["body"] = _parse_body(body)
            if query is not None:
                kwargs["query"] = _parse_query(query)
            return _render(fn(*args, **kwargs), status)

        wrapper.endpoint_meta = meta  # type: ignore[attr-defined]
        return wrapper

    return decorator
