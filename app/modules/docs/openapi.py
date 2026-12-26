"""Builds the OpenAPI 3.1 document from the routes and their `endpoint` metadata, so
the API documentation cannot drift from the code."""

from __future__ import annotations

import re
from typing import Any

from flask import Flask
from pydantic import BaseModel, TypeAdapter

from app.common.api import EndpointMeta

_PARAM = re.compile(r"<(?:(?P<conv>[a-z]+):)?(?P<name>[a-zA-Z_]+)>")
ERROR_SCHEMA = {
    "type": "object",
    "properties": {
        "error": {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "message": {"type": "string"},
                "details": {},
            },
            "required": ["code", "message"],
        }
    },
}


def _schema(tp: Any, defs: dict) -> dict:
    if tp is None:
        return {}
    if tp is dict:
        return {"type": "object"}
    schema = TypeAdapter(tp).json_schema(ref_template="#/components/schemas/{model}")
    for name, definition in schema.pop("$defs", {}).items():
        defs[name] = definition
    if isinstance(tp, type) and issubclass(tp, BaseModel):
        name = tp.__name__
        defs[name] = schema
        return {"$ref": f"#/components/schemas/{name}"}
    return schema


def _query_params(model: type[BaseModel]) -> list[dict]:
    params = []
    for name, field in model.model_fields.items():
        schema = TypeAdapter(field.annotation).json_schema() if field.annotation else {}
        params.append(
            {
                "name": name,
                "in": "query",
                "required": field.is_required(),
                "schema": schema,
                **({"description": field.description} if field.description else {}),
            }
        )
    return params


def build_spec(app: Flask) -> dict:
    defs: dict[str, Any] = {"Error": ERROR_SCHEMA}
    paths: dict[str, dict] = {}
    for rule in app.url_map.iter_rules():
        view = app.view_functions.get(rule.endpoint)
        meta: EndpointMeta | None = getattr(view, "endpoint_meta", None)
        if meta is None:
            continue
        path = _PARAM.sub(lambda m: "{" + m.group("name") + "}", rule.rule)
        for method in sorted((rule.methods or set()) - {"HEAD", "OPTIONS"}):
            op: dict[str, Any] = {
                "summary": meta.summary,
                "tags": meta.tags,
                "operationId": f"{rule.endpoint}_{method.lower()}",
                "parameters": [
                    {
                        "name": m.group("name"),
                        "in": "path",
                        "required": True,
                        "schema": {"type": "integer" if m.group("conv") == "int" else "string"},
                    }
                    for m in _PARAM.finditer(rule.rule)
                ],
                "responses": {},
            }
            if meta.query is not None:
                op["parameters"] += _query_params(meta.query)
            if meta.body is not None:
                op["requestBody"] = {
                    "required": True,
                    "content": {"application/json": {"schema": _schema(meta.body, defs)}},
                }
            if meta.multipart:
                op["requestBody"] = {
                    "required": True,
                    "content": {
                        "multipart/form-data": {
                            "schema": {
                                "type": "object",
                                "properties": {
                                    k: (
                                        {"type": "string", "format": "binary"}
                                        if v == "binary"
                                        else {"type": v}
                                    )
                                    for k, v in meta.multipart.items()
                                },
                            }
                        }
                    },
                }
            ok: dict[str, Any] = {"description": "Success"}
            if meta.response is not None and meta.status != 204:
                ok["content"] = {"application/json": {"schema": _schema(meta.response, defs)}}
            op["responses"][str(meta.status)] = ok
            error_ref = {
                "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}}
            }
            if meta.body or meta.query:
                op["responses"]["422"] = {"description": "Validation error", **error_ref}
            if meta.auth is not None:
                op["security"] = [{"bearerAuth": []}]
                op["responses"]["401"] = {"description": "Not signed in", **error_ref}
                if meta.auth != "user":
                    op["responses"]["403"] = {
                        "description": f"Requires permission {meta.auth}",
                        **error_ref,
                    }
                    op["x-required-permission"] = meta.auth
            for code, text in meta.extra_responses.items():
                op["responses"][str(code)] = {"description": text, **error_ref}
            paths.setdefault(path, {})[method.lower()] = op
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "Market Core API",
            "version": "1.0.0",
            "description": "Amounts are integers in the currency's minor unit (cents for USD).",
            "license": {"name": "Apache-2.0"},
        },
        "servers": [{"url": "/"}],
        "paths": dict(sorted(paths.items())),
        "components": {
            "schemas": dict(sorted(defs.items())),
            "securitySchemes": {"bearerAuth": {"type": "http", "scheme": "bearer"}},
        },
    }
