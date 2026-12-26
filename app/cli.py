"""Flask CLI commands."""

from __future__ import annotations

import click
from flask import Flask


def register_cli(app: Flask) -> None:
    @app.cli.command("seed-roles")
    def seed_roles_cmd() -> None:
        """Create default permissions and staff roles."""
        from app.modules.identity.service import seed_roles

        seed_roles()
        click.echo("Roles seeded")

    @app.cli.command("create-admin")
    @click.option("--email", required=True)
    @click.option("--name", default="Administrator")
    @click.password_option()
    def create_admin_cmd(email: str, name: str, password: str) -> None:
        """Create (or promote) an admin user."""
        from app.modules.identity.service import create_staff_user, seed_roles

        seed_roles()
        user = create_staff_user(email, password, name, ["admin"])
        click.echo(f"Admin ready: {user.email}")

    @app.cli.command("seed-demo")
    def seed_demo_cmd() -> None:
        """Create a small demo catalog, a shipping method and a tax rate (development only)."""
        from app.seed import seed_demo

        if app.config["APP_ENV"] in {"production", "staging"}:
            raise click.ClickException("seed-demo is for development only")
        click.echo(seed_demo())

    @app.cli.command("expire-orders")
    def expire_orders_cmd() -> None:
        """Run the unpaid-order expiry job once."""
        from app.modules.checkout.service import expire_stale_orders

        click.echo(f"Cancelled {expire_stale_orders()} orders")

    @app.cli.command("reconcile-payments")
    def reconcile_cmd() -> None:
        """Run payment and refund reconciliation once."""
        from app.modules.payments.service import reconcile_pending_payments

        click.echo(f"Checked {reconcile_pending_payments()} payments and refunds")

    @app.cli.command("export-openapi")
    @click.argument("path", default="docs/openapi.json")
    def export_openapi_cmd(path: str) -> None:
        """Write the OpenAPI document to a file (kept in the repo for review)."""
        import json

        from app.modules.docs.openapi import build_spec

        with open(path, "w", encoding="utf-8") as fh:
            json.dump(build_spec(app), fh, indent=2, sort_keys=False)
            fh.write("\n")
        click.echo(f"Wrote {path}")
