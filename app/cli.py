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
