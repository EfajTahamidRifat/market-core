"""Create load-test shoppers on a seeded, non-production instance.

    python -m loadtest.prepare --users 300 --out loadtest-users.json

Each shopper is a verified customer with one US address and a 12 hour API token.
Stock is raised so checkouts do not run out during the run. Refuses to run when
APP_ENV is production or staging.
"""

from __future__ import annotations

import argparse
import json
import uuid
from datetime import timedelta

from sqlalchemy import update

from app import create_app
from app.common.time import utcnow
from app.extensions import db
from app.modules.customers.models import Address
from app.modules.identity.models import AccessToken, User
from app.modules.identity.passwords import hash_password
from app.modules.identity.tokens import hash_token, new_token
from app.modules.inventory.models import InventoryItem


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--users", type=int, default=300)
    parser.add_argument("--out", default="loadtest-users.json")
    args = parser.parse_args()
    app = create_app()
    if app.config["APP_ENV"] in {"production", "staging"}:
        raise SystemExit("Refusing to create load-test users outside development.")
    shoppers = []
    with app.app_context():
        password = hash_password(uuid.uuid4().hex)  # nobody signs in with it
        run = uuid.uuid4().hex[:6]
        for n in range(args.users):
            user = User(
                email=f"load-{run}-{n}@example.com",
                password_hash=password,
                full_name="Load Test",
                email_verified_at=utcnow(),
            )
            db.session.add(user)
            db.session.flush()
            address = Address(
                user_id=user.id,
                full_name="Load Test",
                line1="1 Market Street",
                city="Austin",
                region="TX",
                postal_code="78701",
                country="US",
                is_default=True,
            )
            raw = new_token()
            db.session.add_all(
                [
                    address,
                    AccessToken(
                        user_id=user.id,
                        token_hash=hash_token(raw),
                        expires_at=utcnow() + timedelta(hours=12),
                    ),
                ]
            )
            db.session.flush()
            shoppers.append({"token": raw, "address_id": address.id})
        db.session.execute(update(InventoryItem).values(on_hand=1_000_000))
        db.session.commit()
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(shoppers, fh)
    print(f"Wrote {len(shoppers)} shoppers to {args.out}")


if __name__ == "__main__":
    main()
