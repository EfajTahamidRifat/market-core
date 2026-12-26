"""Test fixtures. Tests run against a real PostgreSQL database because inventory and
payment logic depend on its locking and constraint behaviour."""

from __future__ import annotations

import os

import pytest
from sqlalchemy import text

from app import create_app
from app.extensions import db
from app.modules.notifications import mailer

TEST_DB = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://market:market@localhost:5432/market_test"
)


@pytest.fixture(scope="session")
def app():
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": TEST_DB,
            "SECRET_KEY": "test-secret-key-that-is-long-enough-123",
            "MAIL_BACKEND": "memory",
            "PAYMENT_PROVIDER": "fake",
            "RATELIMIT_ENABLED": False,
            "RATELIMIT_STORAGE_URI": "memory://",
            "STRIPE_WEBHOOK_SECRET": "whsec_test_secret",
            "UPLOAD_DIR": "/tmp/market-core-test-uploads",
        }
    )
    from app.tasks import bind_flask_app

    bind_flask_app(app)
    with app.app_context():
        db.drop_all()
        db.create_all()
    yield app


@pytest.fixture(autouse=True)
def _clean_db(app):
    yield
    with app.app_context():
        db.session.remove()
        tables = ", ".join(f'"{t.name}"' for t in db.metadata.sorted_tables)
        db.session.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
        db.session.commit()
    mailer.OUTBOX.clear()


@pytest.fixture
def ctx(app):
    with app.app_context():
        yield
        db.session.remove()


@pytest.fixture(autouse=True)
def queued_notifications(monkeypatch):
    """Capture notification ids instead of sending them to a broker."""
    from app import tasks

    queued: list[int] = []
    monkeypatch.setattr(tasks.send_notification_task, "delay", queued.append)
    return queued


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def factory(app, ctx):
    from tests.factories import Factory

    return Factory()


@pytest.fixture(autouse=True)
def fake_provider(app):
    """A fresh fake payment provider for every test."""
    from app.modules.payments.providers.fake import FakeProvider

    provider = FakeProvider("whsec_test_secret")
    app.extensions["payment_provider"] = provider
    return provider
