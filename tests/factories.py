"""Helpers that build test data directly through the ORM and services."""

from __future__ import annotations

from datetime import timedelta

from app.common.time import utcnow
from app.extensions import db
from app.modules.identity.models import AccessToken, User
from app.modules.identity.passwords import hash_password
from app.modules.identity.service import get_role, seed_roles
from app.modules.identity.tokens import hash_token, new_token

DEFAULT_PASSWORD = "correct horse battery"


class Factory:
    def __init__(self) -> None:
        self._seq = 0
        self._roles_seeded = False

    def seq(self) -> int:
        self._seq += 1
        return self._seq

    def user(self, *, email: str | None = None, verified: bool = True, roles=(), **kw) -> User:
        if roles and not self._roles_seeded:
            seed_roles()
            self._roles_seeded = True
        user = User(
            email=email or f"user{self.seq()}@example.com",
            password_hash=hash_password(kw.pop("password", DEFAULT_PASSWORD)),
            full_name=kw.pop("full_name", "Test User"),
            email_verified_at=utcnow() if verified else None,
            **kw,
        )
        user.roles = [get_role(r) for r in roles]
        user.is_staff = bool(roles)
        db.session.add(user)
        db.session.commit()
        return user

    def token(self, user: User) -> str:
        raw = new_token()
        db.session.add(
            AccessToken(
                user_id=user.id,
                token_hash=hash_token(raw),
                expires_at=utcnow() + timedelta(hours=1),
            )
        )
        db.session.commit()
        return raw

    def headers(self, user: User) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token(user)}"}


# --- commerce helpers ---------------------------------------------------------

from app.modules.catalog.models import Category, Product, ProductVariant  # noqa: E402
from app.modules.customers.models import Address  # noqa: E402
from app.modules.inventory.models import InventoryItem  # noqa: E402
from app.modules.promotions.models import Coupon  # noqa: E402
from app.modules.shipping.models import ShippingMethod, TaxRate  # noqa: E402


def _commerce(self):
    return self


def category(self, name: str = "Shoes", parent: Category | None = None) -> Category:
    n = self.seq()
    c = Category(name=name, slug=f"{name.lower()}-{n}", parent_id=parent.id if parent else None)
    db.session.add(c)
    db.session.commit()
    return c


def product(
    self,
    *,
    name: str = "Trail Runner",
    price: int = 5000,
    stock: int = 10,
    status: str = "active",
    category: Category | None = None,
    brand: str = "Acme",
    description: str = "Light shoe",
    **variant_kw,
) -> Product:
    n = self.seq()
    p = Product(
        name=name,
        slug=f"product-{n}",
        status=status,
        brand=brand,
        description=description,
        category_id=category.id if category else None,
    )
    db.session.add(p)
    db.session.flush()
    v = ProductVariant(
        product_id=p.id,
        sku=f"SKU-{n}",
        name="Default",
        price=price,
        options={"size": "M"},
        **variant_kw,
    )
    db.session.add(v)
    db.session.flush()
    db.session.add(InventoryItem(variant_id=v.id, on_hand=stock, reserved=0, low_stock_threshold=2))
    db.session.commit()
    return p


def variant_of(self, product: Product) -> ProductVariant:
    return product.variants[0]


def address(self, user: User, country: str = "US", region: str = "CA") -> Address:
    a = Address(
        user_id=user.id,
        full_name="Ann Buyer",
        line1="1 Main St",
        city="Springfield",
        region=region,
        postal_code="12345",
        country=country,
        is_default=True,
    )
    db.session.add(a)
    db.session.commit()
    return a


def shipping_method(self, code: str = "standard", base_rate: int = 500, **kw) -> ShippingMethod:
    kw.setdefault("countries", [])
    m = ShippingMethod(code=code, name=code.title(), base_rate=base_rate, **kw)
    db.session.add(m)
    db.session.commit()
    return m


def tax_rate(self, country: str = "US", region: str = "", rate_bp: int = 1000, **kw) -> TaxRate:
    t = TaxRate(country=country, region=region, name="Sales tax", rate_bp=rate_bp, **kw)
    db.session.add(t)
    db.session.commit()
    return t


def coupon(self, code: str = "SAVE10", kind: str = "percent", value: int = 10, **kw) -> Coupon:
    c = Coupon(code=code, kind=kind, value=value, **kw)
    db.session.add(c)
    db.session.commit()
    return c


for _fn in (category, product, variant_of, address, shipping_method, tax_rate, coupon):
    setattr(Factory, _fn.__name__, _fn)
