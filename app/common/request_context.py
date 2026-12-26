"""Helpers for request-scoped values."""

from __future__ import annotations

from flask import request


def client_ip() -> str:
    """Client address. ProxyFix rewrites remote_addr when TRUST_PROXY_HOPS is set."""
    return request.remote_addr or "unknown"
