"""Draws simple, calm garment illustrations for the demo catalog.

The demo store ships without stock photos, so it can be cloned and run offline with no
licence questions. Each picture is a flat garment shape on a warm paper backdrop.
Replace them with real product photos in the admin.
"""

from __future__ import annotations

import io

from PIL import Image, ImageChops, ImageDraw, ImageFilter

W, H = 1200, 1500
PAPER = (236, 230, 220)

Point = tuple[float, float]

# Garment outlines on a 1200 x 1500 canvas. Each kind is a list of polygons.
SHAPES: dict[str, list[list[Point]]] = {
    "tee": [
        [
            (430, 330),
            (520, 300),
            (560, 340),
            (640, 340),
            (680, 300),
            (770, 330),
            (930, 420),
            (880, 560),
            (800, 525),
            (800, 1150),
            (400, 1150),
            (400, 525),
            (320, 560),
            (270, 420),
        ]
    ],
    "shirt": [
        [
            (440, 320),
            (530, 290),
            (600, 360),
            (670, 290),
            (760, 320),
            (880, 400),
            (960, 1000),
            (870, 1020),
            (790, 560),
            (800, 1180),
            (400, 1180),
            (410, 560),
            (330, 1020),
            (240, 1000),
            (320, 400),
        ]
    ],
    "knit": [
        [
            (450, 330),
            (540, 300),
            (600, 330),
            (660, 300),
            (750, 330),
            (890, 420),
            (960, 1010),
            (880, 1040),
            (800, 600),
            (810, 1120),
            (390, 1120),
            (400, 600),
            (320, 1040),
            (240, 1010),
            (310, 420),
        ]
    ],
    "coat": [
        [
            (450, 280),
            (540, 250),
            (600, 330),
            (660, 250),
            (750, 280),
            (880, 370),
            (960, 1030),
            (875, 1050),
            (810, 560),
            (840, 1330),
            (360, 1330),
            (390, 560),
            (325, 1050),
            (240, 1030),
            (320, 370),
        ]
    ],
    "jacket": [
        [
            (450, 320),
            (540, 290),
            (600, 370),
            (660, 290),
            (750, 320),
            (890, 410),
            (960, 990),
            (880, 1010),
            (805, 600),
            (810, 1060),
            (390, 1060),
            (395, 600),
            (320, 1010),
            (240, 990),
            (310, 410),
        ]
    ],
    "trousers": [
        [
            (420, 260),
            (780, 260),
            (800, 330),
            (860, 1300),
            (680, 1300),
            (600, 560),
            (520, 1300),
            (340, 1300),
            (400, 330),
        ]
    ],
}

# Detail lines drawn on top of the shape (collars, plackets, hems).
DETAILS: dict[str, list[list[Point]]] = {
    "tee": [[(560, 340), (600, 385), (640, 340)]],
    "shirt": [[(600, 360), (600, 1180)], [(530, 290), (600, 360), (670, 290)]],
    "knit": [[(400, 1075), (810, 1075)], [(540, 300), (600, 360), (660, 300)]],
    "coat": [[(600, 330), (560, 700), (600, 1330)], [(540, 250), (520, 560), (600, 700)]],
    "jacket": [[(600, 370), (600, 1060)], [(540, 290), (530, 560), (600, 640)]],
    "trousers": [[(400, 330), (800, 330)], [(600, 330), (600, 560)]],
}


def _hex(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _shade(rgb: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    return tuple(max(0, min(255, round(c * factor))) for c in rgb)  # type: ignore[return-value]


def _backdrop(seed: int) -> Image.Image:
    base = Image.new("RGB", (W, H), PAPER)
    glow = Image.new("L", (W, H), 0)
    ImageDraw.Draw(glow).ellipse((150, 120, 1050, 1250), fill=255)
    glow = glow.filter(ImageFilter.GaussianBlur(220))
    light = Image.new("RGB", (W, H), (247, 243, 236))
    base = Image.composite(light, base, glow)
    noise = Image.effect_noise((W, H), 14).convert("RGB")
    base = ImageChops.blend(base, ImageChops.multiply(base, noise), 0.06 + (seed % 7) / 350)
    return base


def garment(kind: str, color: str, seed: int = 0) -> Image.Image:
    """Return a full-size product picture of one garment in one colour."""
    rgb = _hex(color)
    img = _backdrop(seed)
    polygons = SHAPES[kind]

    shadow = Image.new("L", (W, H), 0)
    sd = ImageDraw.Draw(shadow)
    for poly in polygons:
        sd.polygon([(x + 18, y + 30) for x, y in poly], fill=110)
    shadow = shadow.filter(ImageFilter.GaussianBlur(28))
    img = Image.composite(Image.new("RGB", (W, H), (120, 110, 98)), img, shadow)

    mask = Image.new("L", (W, H), 0)
    md = ImageDraw.Draw(mask)
    for poly in polygons:
        md.polygon(poly, fill=255)
    cloth = Image.new("RGB", (W, H), rgb)
    gradient = Image.linear_gradient("L").resize((W, H)).point(lambda v: 255 - v // 3)
    cloth = ImageChops.multiply(cloth, Image.merge("RGB", [gradient] * 3))
    cloth = ImageChops.add(cloth, Image.new("RGB", (W, H), _shade(rgb, 0.12)))
    img.paste(cloth, (0, 0), mask)

    draw = ImageDraw.Draw(img)
    line = _shade(rgb, 0.72) if sum(rgb) > 240 else _shade(rgb, 1.45)
    for detail in DETAILS.get(kind, []):
        draw.line(detail, fill=line, width=5, joint="curve")
    return img


def detail(kind: str, color: str, seed: int = 0) -> Image.Image:
    """A close crop of the same garment, used as the second card image."""
    full = garment(kind, color, seed + 1)
    box = (300, 200, 900, 950)
    return full.crop(box).resize((W, H), Image.Resampling.LANCZOS)


def to_jpeg(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=84, optimize=True, progressive=True)
    return out.getvalue()
