"""Jinja filters and globals shared by the storefront and admin templates."""

from __future__ import annotations

from datetime import datetime

from flask import Flask, current_app, request

from app.common.money import ZERO_DECIMAL_CURRENCIES
from app.web import page_cache
from app.web import session as web_session

SYMBOLS = {"usd": "$", "eur": "€", "gbp": "£", "bdt": "৳", "inr": "₹", "aud": "A$", "cad": "C$"}


def money(amount: int | None, currency: str | None = None) -> str:
    if amount is None:
        return ""
    currency = (currency or current_app.config["STORE_CURRENCY"]).lower()
    symbol = SYMBOLS.get(currency, currency.upper() + " ")
    if currency in ZERO_DECIMAL_CURRENCIES:
        return f"{symbol}{amount:,}"
    return f"{symbol}{amount // 100:,}.{amount % 100:02d}"


def date(value: datetime | None, fmt: str = "%d %b %Y") -> str:
    return value.strftime(fmt) if value else ""


def status_label(value: str) -> str:
    return value.replace("_", " ").capitalize()


def register(app: Flask) -> None:
    app.jinja_env.filters["money"] = money
    app.jinja_env.filters["date"] = date
    app.jinja_env.filters["status"] = status_label
    app.jinja_env.globals["csrf_token"] = page_cache.csrf_token
    app.jinja_env.globals["can"] = web_session.can

    @app.context_processor
    def inject() -> dict:
        from app.web.cart_state import cart_count

        return {
            "current_user": web_session.user(),
            "store_name": current_app.config["STORE_NAME"],
            "cart_count": (
                page_cache.CART_MARK
                if page_cache.rendering_for_cache()
                else cart_count()
                if request.blueprint in WEB_BLUEPRINTS
                else 0
            ),
        }


WEB_BLUEPRINTS = {"shop", "account", "checkout", "admin"}
