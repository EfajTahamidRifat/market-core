"""Small helpers to validate HTML form posts with the same Pydantic models as the API."""

from __future__ import annotations

from typing import Any, TypeVar

from flask import request
from pydantic import BaseModel, ValidationError

M = TypeVar("M", bound=BaseModel)


def parse(model: type[M], data: dict[str, Any] | None = None) -> tuple[M | None, dict[str, str]]:
    raw = {k: v for k, v in (data or request.form.to_dict()).items() if k != "csrf_token"}
    for key, value in list(raw.items()):
        if value == "" and key in model.model_fields and not model.model_fields[key].is_required():
            raw.pop(key)
    try:
        return model.model_validate(raw), {}
    except ValidationError as exc:
        errors: dict[str, str] = {}
        for err in exc.errors(include_url=False, include_input=False):
            field = str(err["loc"][0]) if err["loc"] else "__all__"
            errors.setdefault(field, friendly(err))
        return None, errors


def friendly(err: Any) -> str:
    """Turn a Pydantic error into a short sentence a shopper can act on."""
    kind = err.get("type", "")
    if kind == "missing" or (
        kind == "string_too_short" and err.get("ctx", {}).get("min_length") == 1
    ):
        return "This field is required."
    if kind == "value_error" and "email" in err["msg"]:
        return "Enter a valid email address."
    if kind == "string_too_long":
        return f"Use {err['ctx']['max_length']} characters or fewer."
    if kind == "string_pattern_mismatch":
        return "This value has characters that are not allowed."
    return str(err["msg"]).removeprefix("Value error, ")


def checkbox(name: str) -> bool:
    return request.form.get(name) in {"on", "true", "1", "yes"}
