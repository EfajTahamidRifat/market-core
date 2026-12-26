"""Registers each domain module's blueprint. Order does not matter."""

from flask import Flask


def register_modules(app: Flask) -> None:
    from app.modules.identity.api import bp as identity_bp
    from app.modules.notifications.service import register_session_hooks
    from app.modules.system.api import bp as system_bp

    # Import every model module so SQLAlchemy and Alembic see all tables.
    from app.modules import models_registry  # noqa: F401

    app.register_blueprint(system_bp)
    app.register_blueprint(identity_bp)
    with app.app_context():
        register_session_hooks()
