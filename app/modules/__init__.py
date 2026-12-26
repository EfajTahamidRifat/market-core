"""Registers each domain module's blueprint. Order does not matter."""

from flask import Flask


def register_modules(app: Flask) -> None:
    from app.modules.system.api import bp as system_bp

    app.register_blueprint(system_bp)
