"""Draws fabric studies for the demo catalog.

The demo store ships without stock photos, so it can be cloned and run offline with no
licence questions. Each product picture is a softly lit, draped fabric close-up in the
garment's colour and weave (twill, rib knit, oxford, brushed wool, cotton jersey). The
second picture is a macro of the weave with a woven brand label. Replace them with real
product photos in the admin.
"""

from __future__ import annotations

import io
import os

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

W, H = 1200, 1500

# Which weave each garment drawing uses.
WEAVES = {
    "coat": "wool",
    "jacket": "twill",
    "knit": "rib",
    "shirt": "oxford",
    "tee": "jersey",
    "trousers": "twill",
}

FONT_PATH = os.path.join(
    os.path.dirname(__file__), "static", "fonts", "cormorant-garamond-latin-500-normal.woff2"
)

RGB = tuple[int, int, int]


def _hex(value: str) -> RGB:
    value = value.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _scale(rgb: RGB, factor: float) -> RGB:
    return (int(rgb[0] * factor), int(rgb[1] * factor), int(rgb[2] * factor))


def _noise(size: tuple[int, int], sigma: int, seed: int) -> Image.Image:
    big = Image.effect_noise((size[0] + 64, size[1] + 64), sigma)
    off = seed % 64
    return big.crop((off, off, off + size[0], off + size[1]))


def _weave(kind: str, size: tuple[int, int], seed: int) -> Image.Image:
    """A grey-scale weave texture around mid grey."""
    w, h = size
    tex = Image.new("L", size, 128)
    d = ImageDraw.Draw(tex)
    if kind == "twill":
        for x in range(-h, w, 7):
            d.line([(x, h), (x + h, 0)], fill=150, width=3)
            d.line([(x + 3, h), (x + 3 + h, 0)], fill=104, width=2)
        tex = tex.filter(ImageFilter.GaussianBlur(1.1))
    elif kind == "rib":
        for x in range(0, w, 14):
            d.rectangle([x, 0, x + 6, h], fill=160)
            d.rectangle([x + 8, 0, x + 12, h], fill=96)
        tex = tex.filter(ImageFilter.GaussianBlur(2.2))
        loops = _noise((w // 6, h // 3), 40, seed).resize(size, Image.Resampling.BICUBIC)
        tex = ImageChops.blend(tex, loops, 0.25)
    elif kind == "oxford":
        for x in range(0, w, 6):
            d.line([(x, 0), (x, h)], fill=146, width=2)
        for y in range(0, h, 6):
            d.line([(0, y), (w, y)], fill=110, width=2)
        tex = tex.filter(ImageFilter.GaussianBlur(0.9))
    elif kind == "wool":
        brushed = _noise((w // 3, h // 3), 50, seed).resize(size, Image.Resampling.BICUBIC)
        tex = ImageChops.blend(
            brushed.filter(ImageFilter.GaussianBlur(2)), _noise(size, 26, seed), 0.35
        )
    else:  # jersey
        for y in range(0, h, 5):
            d.line([(0, y), (w, y)], fill=140, width=2)
        tex = tex.filter(ImageFilter.GaussianBlur(1.3))
        tex = ImageChops.blend(tex, _noise(size, 24, seed), 0.3)
    return ImageOps.autocontrast(tex, cutoff=1).point(lambda v: 96 + v * 64 // 255)


def _drape(size: tuple[int, int], seed: int, strength: float) -> Image.Image:
    """Soft folds of light and shadow, as if the cloth hangs in a north-lit studio."""
    w, h = size
    folds = Image.new("L", size, 128)
    d = ImageDraw.Draw(folds)
    for i, frac in enumerate([0.12, 0.31, 0.47, 0.66, 0.83]):
        x = int(w * (frac + ((seed * (i + 3)) % 9 - 4) / 100))
        tone = 190 if i % 2 == 0 else 70
        d.polygon(
            [(x - w // 30, 0), (x + w // 13, 0), (x + w // 5, h), (x + w // 40, h)], fill=tone
        )
    folds = folds.filter(ImageFilter.GaussianBlur(max(w, h) // 16))
    side = int((w * w + h * h) ** 0.5) + 2
    big = Image.linear_gradient("L").resize((side, side))
    big = big.rotate(-35, resample=Image.Resampling.BICUBIC)
    left, top = (side - w) // 2, (side - h) // 2
    light = ImageOps.invert(big.crop((left, top, left + w, top + h)))
    mixed = ImageChops.blend(folds, light, 0.45)
    return ImageEnhance.Contrast(mixed).enhance(strength)


def _vignette(size: tuple[int, int]) -> Image.Image:
    w, h = size
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).ellipse((-w * 0.25, -h * 0.2, w * 1.25, h * 1.2), fill=255)
    return mask.filter(ImageFilter.GaussianBlur(min(w, h) // 5))


def _tint(gray: Image.Image, rgb: RGB) -> Image.Image:
    """Map a grey image onto a colour, with mid grey becoming the colour itself."""
    dark = _scale(rgb, 0.42)
    light = (
        min(255, int(rgb[0] + (255 - rgb[0]) * 0.42)),
        min(255, int(rgb[1] + (255 - rgb[1]) * 0.42)),
        min(255, int(rgb[2] + (255 - rgb[2]) * 0.42)),
    )
    return ImageOps.colorize(gray, black=dark, white=light, mid=rgb)


def _finish(img: Image.Image, rgb: RGB, edge: float, seed: int) -> Image.Image:
    img = Image.composite(img, Image.new("RGB", img.size, _scale(rgb, edge)), _vignette(img.size))
    grain = _noise(img.size, 10, seed).convert("RGB")
    return ImageChops.blend(img, ImageChops.overlay(img, grain), 0.32)


def garment(kind: str, color: str, seed: int = 0) -> Image.Image:
    """A full-size product picture: the garment's cloth, draped and studio lit."""
    rgb = _hex(color)
    weave = _weave(WEAVES.get(kind, "jersey"), (W, H), seed)
    gray = ImageChops.overlay(_drape((W, H), seed, 1.35), weave)
    return _finish(_tint(gray, rgb), rgb, 0.55, seed + 11)


def detail(kind: str, color: str, seed: int = 0, label: str = "ATELIER") -> Image.Image:
    """A macro of the weave with a small woven label stitched on."""
    rgb = _hex(color)
    small = (W // 2, H // 2)
    weave = _weave(WEAVES.get(kind, "jersey"), small, seed + 5)
    gray = ImageChops.overlay(_drape(small, seed + 2, 0.8), weave)
    img = _tint(gray.resize((W, H), Image.Resampling.BICUBIC), rgb)

    lw, lh = 440, 150
    x0, y0 = (W - lw) // 2, int(H * 0.42)
    shadow = Image.new("L", (W, H), 0)
    ImageDraw.Draw(shadow).rectangle([x0 + 10, y0 + 16, x0 + lw + 10, y0 + lh + 16], fill=120)
    img = Image.composite(
        Image.new("RGB", (W, H), _scale(rgb, 0.5)), img, shadow.filter(ImageFilter.GaussianBlur(14))
    )
    tape_gray = _weave("oxford", (lw, lh), seed).point(lambda v: 128 + (v - 128) // 3)
    tape = _tint(tape_gray, (238, 231, 217))
    td = ImageDraw.Draw(tape)
    td.rectangle([10, 10, lw - 11, lh - 11], outline=(122, 98, 72), width=2)
    try:
        font = ImageFont.truetype(FONT_PATH, 56)
    except OSError:
        font = None  # no font: a plain label still reads as a label
    if font is not None:
        text = " ".join(label)
        box = td.textbbox((0, 0), text, font=font)
        pos = ((lw - (box[2] - box[0])) / 2, (lh - (box[3] - box[1])) / 2 - box[1])
        td.text(pos, text, font=font, fill=(58, 48, 40))
    img.paste(tape, (x0, y0))
    return _finish(img, rgb, 0.6, seed + 13)


def to_jpeg(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=86, optimize=True, progressive=True)
    return out.getvalue()
