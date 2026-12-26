"""Write audit entries inside the caller's transaction, so an action and its log
entry are committed (or rolled back) together."""

from __future__ import annotations

from typing import Any

from flask import g, has_request_context, request

from app.extensions import db
from app.modules.audit.models import AuditLog

REDACTED_KEYS = {"password", "password_hash", "token", "secret", "client_secret"}


def _redact(data: Any) -> Any:
    if isinstance(data, dict):
        return {
            k: ("[redacted]" if k in REDACTED_KEYS else _redact(v)) for k, v in data.items()
        }
    if isinstance(data, list):
        return [_redact(v) for v in data]
    return data


def record(
    action: str,
    entity_type: str,
    entity_id: Any,
    changes: dict[str, Any] | None = None,
    actor_id: int | None = None,
) -> AuditLog:
    ip = request_id = None
    if has_request_context():
        ip = request.remote_addr
        request_id = g.get("request_id")
        if actor_id is None and g.get("current_user") is not None:
            actor_id = g.current_user.id
    entry = AuditLog(
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id),
        changes=_redact(changes or {}),
        ip_address=ip,
        request_id=request_id,
    )
    db.session.add(entry)
    return entry
