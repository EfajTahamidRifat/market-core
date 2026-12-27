"""Market Core application factory."""

from __future__ import annotations

from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix

from app.config import Settings
from app.extensions import db, limiter, migrate


def create_app(overrides: dict | None = None) -> Flask:
    settings = Settings.from_env(overrides)
    app = Flask(__name__)
    app.config.update(settings.as_flask_config())
    app.config["SETTINGS"] = settings
    app.json.sort_keys = False  # type: ignore[attr-defined]

    from app.common.observability import configure_logging, init_sentry, register_request_hooks

    if not settings.TESTING:
        configure_logging()
    init_sentry(settings.SENTRY_DSN, settings.APP_ENV)

    if settings.TRUST_PROXY_HOPS:
        n = settings.TRUST_PROXY_HOPS
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=n, x_proto=n, x_host=n)  # type: ignore[method-assign]

    db.init_app(app)
    migrate.init_app(app, db, directory="migrations")
    app.config["RATELIMIT_STORAGE_URI"] = settings.RATELIMIT_STORAGE_URI
    limiter.init_app(app)

    from app.common.errors import register_error_handlers
    from app.common.security_headers import register_security_headers

    register_error_handlers(app)
    register_request_hooks(app)
    register_security_headers(app)

    from app.modules import register_modules

    register_modules(app)

    from app.web import register_web

    register_web(app)

    from app.cli import register_cli

    register_cli(app)
    return app
