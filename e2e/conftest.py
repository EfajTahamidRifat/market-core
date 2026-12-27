"""End-to-end browser tests against a running server.

Run the app with demo data, then:  E2E_BASE_URL=http://127.0.0.1:5000 pytest e2e
Set E2E_SCREENSHOTS to a folder to save page screenshots.
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest

BASE_URL = os.environ.get("E2E_BASE_URL", "")
SHOTS = os.environ.get("E2E_SCREENSHOTS", "")
ADMIN_EMAIL = os.environ.get("E2E_ADMIN_EMAIL", "admin@example.com")
ADMIN_PASSWORD = os.environ.get("E2E_ADMIN_PASSWORD", "")


def pytest_collection_modifyitems(config, items):
    if BASE_URL:
        return
    skip = pytest.mark.skip(reason="E2E_BASE_URL is not set")
    for item in items:
        item.add_marker(skip)


@pytest.fixture(scope="session")
def base_url() -> str:
    return BASE_URL.rstrip("/")


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args):
    return {**browser_context_args, "viewport": {"width": 1440, "height": 900}}


@pytest.fixture
def shot(page):
    """Save a full-page screenshot when E2E_SCREENSHOTS is set."""

    def take(name: str, full_page: bool = True) -> None:
        if not SHOTS:
            return
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        page.wait_for_timeout(900)  # let entrance motion settle
        page.screenshot(path=os.path.join(SHOTS, f"{name}.png"), full_page=full_page)

    return take


@pytest.fixture
def csp_errors(page):
    """Collect Content-Security-Policy violations reported by the browser."""
    errors: list[str] = []
    page.on(
        "console",
        lambda msg: errors.append(msg.text) if "Content Security Policy" in msg.text else None,
    )
    return errors


def mark_verified(email: str) -> None:
    """Confirm a test shopper's email directly, as clicking the emailed link would."""
    from sqlalchemy import create_engine, text

    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE users SET email_verified_at = now() WHERE email = :email"),
            {"email": email},
        )
    engine.dispose()


def new_email() -> str:
    return f"shopper-{uuid.uuid4().hex[:10]}@example.com"
