"""Server-rendered storefront and admin console (Jinja2 templates).

The pages call the same service layer as the JSON API, so every business rule is
enforced once. They use cookie sessions with CSRF tokens instead of bearer tokens.
"""

from __future__ import annotations

from flask import Flask


def register_web(app: Flask) -> None:
    from app.web import account, admin, csrf, helpers, shop, storefront_checkout
    from app.web import session as web_session

    for bp in (shop.bp, account.bp, storefront_checkout.bp, admin.bp):
        bp.before_request(web_session.load_user)
        bp.before_request(csrf.protect)
        app.register_blueprint(bp)
    helpers.register(app)
