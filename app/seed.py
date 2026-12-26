"""Demo data for local development and load tests. Not used in production."""

from __future__ import annotations

from sqlalchemy import select

from app.extensions import db
from app.modules.catalog.models import Category, Product, ProductVariant
from app.modules.identity.service import seed_roles
from app.modules.inventory.models import InventoryItem
from app.modules.shipping.models import ShippingMethod, TaxRate

DEMO = [
    ("Apparel", "Everyday Tee", "Soft cotton t-shirt", 1800, ["S", "M", "L"]),
    ("Apparel", "Rain Jacket", "Waterproof shell with taped seams", 8900, ["M", "L"]),
    ("Footwear", "Trail Runner", "Light trail running shoe", 12000, ["40", "41", "42", "43"]),
    ("Footwear", "Canvas Sneaker", "Classic low-top sneaker", 5500, ["40", "42"]),
    ("Accessories", "Wool Beanie", "Warm merino beanie", 2500, ["One size"]),
    ("Accessories", "Leather Wallet", "Slim bifold wallet", 4500, ["One size"]),
]


def seed_demo() -> str:
    seed_roles()
    if db.session.execute(select(Product.id).limit(1)).first():
        return "Catalog already has products; nothing added"
    categories: dict[str, Category] = {}
    for n, (cat, name, desc, price, sizes) in enumerate(DEMO, start=1):
        if cat not in categories:
            categories[cat] = Category(name=cat, slug=cat.lower())
            db.session.add(categories[cat])
            db.session.flush()
        product = Product(
            name=name,
            slug=name.lower().replace(" ", "-"),
            description=desc,
            brand="Market",
            status="active",
            category_id=categories[cat].id,
        )
        db.session.add(product)
        db.session.flush()
        for size in sizes:
            variant = ProductVariant(
                product_id=product.id,
                sku=f"DEMO-{n}-{size}".replace(" ", ""),
                name=size,
                options={"size": size},
                price=price,
            )
            db.session.add(variant)
            db.session.flush()
            db.session.add(InventoryItem(variant_id=variant.id, on_hand=100, reserved=0))
    db.session.add(
        ShippingMethod(
            code="standard",
            name="Standard",
            base_rate=500,
            per_item_rate=100,
            free_over=10000,
            countries=[],
        )
    )
    db.session.add(TaxRate(country="US", region="", name="Sales tax", rate_bp=800))
    db.session.commit()
    return f"Added {len(DEMO)} products"
