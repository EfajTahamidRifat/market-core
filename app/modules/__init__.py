"""Registers each domain module's blueprint."""

from flask import Flask

BLUEPRINTS = [
    "app.modules.system.api",
    "app.modules.identity.api",
    "app.modules.customers.api",
    "app.modules.catalog.api",
    "app.modules.inventory.api",
    "app.modules.cart.api",
    "app.modules.orders.api",
    "app.modules.payments.api",
    "app.modules.refunds.api",
    "app.modules.shipping.api",
    "app.modules.promotions.api",
    "app.modules.reviews.api",
    "app.modules.analytics.api",
    "app.modules.docs.api",
]


def register_modules(app: Flask) -> None:
    import importlib

    from app.modules import models_registry  # noqa: F401
    from app.modules.notifications.service import register_session_hooks

    for path in BLUEPRINTS:
        app.register_blueprint(importlib.import_module(path).bp)
    with app.app_context():
        register_session_hooks()
