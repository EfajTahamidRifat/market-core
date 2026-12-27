"""Demo clothing catalog for local development, screenshots and load tests.

Not used in production. Product pictures are drawn by ``app.seed_art`` so the demo needs
no network access and carries no third-party image licences.
"""

from __future__ import annotations

import os
import uuid

from sqlalchemy import select

from app.extensions import db
from app.modules.catalog.images import upload_dir
from app.modules.catalog.models import Category, Product, ProductImage, ProductVariant
from app.modules.identity.service import seed_roles
from app.modules.inventory.models import InventoryItem
from app.modules.promotions.models import Coupon
from app.modules.shipping.models import ShippingMethod, TaxRate
from app.seed_art import H, W, detail, garment, to_jpeg

COLORS = {
    "black": "#1c1b19",
    "ivory": "#efe9dc",
    "white": "#f7f5f0",
    "camel": "#b48a5a",
    "sand": "#d8c7a8",
    "olive": "#6b6a45",
    "navy": "#243049",
    "charcoal": "#3b3a38",
    "stone": "#bdb5a6",
    "rust": "#9b4e2f",
    "sage": "#9aa58a",
    "chocolate": "#4e3426",
    "oat": "#e2d6c1",
    "ecru": "#e8dfcc",
}

CATEGORIES = [
    ("Outerwear", "outerwear", "Coats and jackets cut to layer through the seasons."),
    ("Knitwear", "knitwear", "Soft wool and cotton knits that keep their shape."),
    ("Tops", "tops", "Shirts and tees in honest, breathable fabrics."),
    ("Trousers", "trousers", "Relaxed and tailored trousers for every day."),
]

TOP_SIZES = ["XS", "S", "M", "L", "XL"]
WAIST_SIZES = ["28", "30", "32", "34", "36"]

# (category slug, name, drawing, price in cents, compare-at or None, colours, description)
PRODUCTS = [
    (
        "outerwear",
        "Wool Overcoat",
        "coat",
        42000,
        None,
        ["camel", "charcoal"],
        "A long, single-breasted coat in brushed Italian wool. Soft shoulders, a clean "
        "notch lapel and deep pockets. Cut to sit easily over knitwear.",
    ),
    (
        "outerwear",
        "Field Jacket",
        "jacket",
        24000,
        28000,
        ["olive", "sand"],
        "Waxed cotton field jacket with four patch pockets and a corduroy collar. "
        "It softens and creases with wear.",
    ),
    (
        "outerwear",
        "Quilted Liner",
        "jacket",
        16500,
        None,
        ["navy", "black"],
        "Light, diamond-quilted liner. Wear it alone in autumn or under a coat in winter.",
    ),
    (
        "outerwear",
        "Trench Coat",
        "coat",
        36000,
        None,
        ["stone"],
        "A classic double-breasted trench in dense cotton gabardine with a removable belt.",
    ),
    (
        "knitwear",
        "Merino Crewneck",
        "knit",
        12800,
        None,
        ["oat", "charcoal", "navy"],
        "Fine-gauge extra fine merino crewneck. Light enough for every season, warm "
        "enough for most.",
    ),
    (
        "knitwear",
        "Lambswool Sweater",
        "knit",
        14500,
        17500,
        ["rust", "ecru"],
        "Chunky ribbed lambswool knit with a relaxed body and dropped shoulders.",
    ),
    (
        "knitwear",
        "Cashmere Rollneck",
        "knit",
        26000,
        None,
        ["black", "camel"],
        "Pure cashmere rollneck with a brushed, soft finish.",
    ),
    (
        "tops",
        "Oxford Shirt",
        "shirt",
        9800,
        None,
        ["white", "sage"],
        "Garment-washed oxford cloth shirt with a soft button-down collar.",
    ),
    (
        "tops",
        "Heavyweight Tee",
        "tee",
        4800,
        None,
        ["white", "black", "oat"],
        "A 280 gsm organic cotton tee with a sturdy rib collar. Boxy, slightly cropped fit.",
    ),
    (
        "tops",
        "Linen Camp Shirt",
        "shirt",
        11000,
        13000,
        ["ecru", "chocolate"],
        "Open-collar shirt in washed linen. Cool, loose and made for warm days.",
    ),
    (
        "trousers",
        "Pleated Wool Trouser",
        "trousers",
        16800,
        None,
        ["charcoal", "sand"],
        "Single-pleat trouser in wool flannel with a high rise and tapered leg.",
    ),
    (
        "trousers",
        "Wide Chino",
        "trousers",
        11800,
        None,
        ["stone", "navy", "olive"],
        "Relaxed, wide-leg chino in brushed cotton twill with a soft, lived-in hand.",
    ),
]


def _slug(name: str) -> str:
    return name.lower().replace(" ", "-")


def _save_image(
    product: Product, kind: str, color: str, position: int, variant_id: int | None, close: bool
) -> None:
    seed = product.id * 31 + position
    draw = detail if close else garment
    name = f"{uuid.uuid4().hex}.jpg"
    with open(os.path.join(upload_dir(), name), "wb") as fh:
        fh.write(to_jpeg(draw(kind, COLORS[color], seed)))
    db.session.add(
        ProductImage(
            product_id=product.id,
            variant_id=variant_id,
            file_name=name,
            content_type="image/jpeg",
            alt_text=f"{product.name} in {color}" + (", close up" if close else ""),
            position=position,
            width=W,
            height=H,
        )
    )


def _stock_for(n: int, size: str, sizes: list[str]) -> int:
    """Leave a few sizes sold out or low so the storefront shows those states."""
    if size == sizes[0] and n % 4 == 0:
        return 0
    if size == sizes[-1]:
        return 2
    return 25


def _add_product(n: int, row: tuple, categories: dict[str, Category]) -> None:
    cat, name, kind, price, compare_at, colors, description = row
    product = Product(
        name=name,
        slug=_slug(name),
        description=description,
        brand="Atelier",
        status="active",
        category_id=categories[cat].id,
    )
    db.session.add(product)
    db.session.flush()
    sizes = WAIST_SIZES if kind == "trousers" else TOP_SIZES
    position = 0
    for color in colors:
        first_variant_id: int | None = None
        for size in sizes:
            variant = ProductVariant(
                product_id=product.id,
                sku=f"AT-{n:02d}-{color[:3].upper()}-{size}",
                name=f"{color.capitalize()} / {size}",
                options={"color": color.capitalize(), "size": size},
                price=price,
                compare_at_price=compare_at,
                weight_grams=1400 if kind == "coat" else 450,
            )
            db.session.add(variant)
            db.session.flush()
            first_variant_id = first_variant_id or variant.id
            db.session.add(
                InventoryItem(variant_id=variant.id, on_hand=_stock_for(n, size, sizes), reserved=0)
            )
        _save_image(product, kind, color, position, first_variant_id, close=False)
        position += 1
        if color == colors[0]:
            _save_image(product, kind, color, position, None, close=True)
            position += 1


def seed_demo() -> str:
    seed_roles()
    if db.session.execute(select(Product.id).limit(1)).first():
        return "Catalog already has products; nothing added"
    categories: dict[str, Category] = {}
    for position, (name, slug, description) in enumerate(CATEGORIES):
        categories[slug] = Category(
            name=name, slug=slug, description=description, position=position
        )
        db.session.add(categories[slug])
    db.session.flush()
    for n, row in enumerate(PRODUCTS, start=1):
        _add_product(n, row, categories)
    db.session.add_all(
        [
            ShippingMethod(
                code="standard",
                name="Standard delivery",
                base_rate=800,
                per_item_rate=0,
                free_over=15000,
                countries=[],
                min_days=3,
                max_days=6,
            ),
            ShippingMethod(
                code="express",
                name="Express delivery",
                base_rate=2000,
                per_item_rate=0,
                countries=["US", "CA", "GB"],
                min_days=1,
                max_days=2,
            ),
            TaxRate(country="US", region="", name="Sales tax", rate_bp=800),
            Coupon(
                code="WELCOME10",
                description="10% off a first order",
                kind="percent",
                value=10,
                min_subtotal=0,
                per_customer_limit=1,
            ),
        ]
    )
    db.session.commit()
    return f"Added {len(PRODUCTS)} products in {len(CATEGORIES)} categories"
