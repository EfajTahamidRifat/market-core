"""Short-lived page cache for anonymous shoppers.

Most storefront traffic is people browsing without signing in, and those pages are the
same for everyone apart from two small details: the CSRF token in the add-to-bag form
and the number in the bag icon. We render such a page once with placeholders for those
two details, keep the HTML in Redis for a few seconds (``PAGE_CACHE_SECONDS``, default
30), and fill in the visitor's own token and bag count when serving it.

Pages are never cached for signed-in users, for visitors with a pending flash message,
or for anything but GET. If Redis is unavailable the page is simply rendered.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable
from functools import wraps
from typing import Any

from flask import Response, current_app, g, request, session

from app.web import csrf
from app.web import session as web_session

logger = logging.getLogger(__name__)

CSRF_MARK = "__mc_csrf_token__"
CART_MARK = "__mc_cart_count__"
_client: Any = None


def _redis() -> Any:
    global _client
    if _client is None:
        import redis

        _client = redis.Redis.from_url(
            current_app.config["REDIS_URL"], socket_timeout=0.2, socket_connect_timeout=0.2
        )
    return _client


def _ttl() -> int:
    if current_app.testing and not current_app.config.get("PAGE_CACHE_IN_TESTS"):
        return 0
    return int(current_app.config.get("PAGE_CACHE_SECONDS", 30))


def rendering_for_cache() -> bool:
    return bool(g.get("page_cache_render"))


def csrf_token() -> str:
    """The template global: a placeholder while a cacheable page is rendered."""
    return CSRF_MARK if rendering_for_cache() else csrf.get_token()


def _key() -> str:
    digest = hashlib.sha256(request.full_path.encode("utf-8", "replace")).hexdigest()
    return f"page:v1:{request.host}:{digest}"


def _fill(html: str) -> str:
    from app.web.cart_state import cart_count

    if CSRF_MARK in html:
        html = html.replace(CSRF_MARK, csrf.get_token())
    return html.replace(CART_MARK, str(cart_count()))


def cached_page(view: Callable[..., Any]) -> Callable[..., Any]:
    @wraps(view)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        ttl = _ttl()
        if (
            not ttl
            or request.method != "GET"
            or web_session.user() is not None
            or session.get("_flashes")
            or len(request.query_string) > 200
        ):
            return view(*args, **kwargs)
        key = _key()
        try:
            hit = _redis().get(key)
        except Exception:  # noqa: BLE001 - the cache is optional
            logger.warning("page_cache_unavailable")
            return view(*args, **kwargs)
        if hit is not None:
            return Response(_fill(hit.decode("utf-8")), mimetype="text/html")
        g.page_cache_render = True
        try:
            result = view(*args, **kwargs)
        finally:
            g.page_cache_render = False
        if not isinstance(result, str):
            return result  # redirects, errors and tuples are never cached
        try:
            _redis().setex(key, ttl, result.encode("utf-8"))
        except Exception:  # noqa: BLE001
            logger.warning("page_cache_unavailable")
        return Response(_fill(result), mimetype="text/html")

    return wrapper
