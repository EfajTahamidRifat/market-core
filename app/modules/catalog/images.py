"""Product image uploads.

Uploads are treated as hostile: size is capped, the file is decoded with Pillow to
prove it is a real JPEG/PNG/WebP image, pixel count is capped (decompression bombs),
and the image is re-encoded so metadata and any trailing payload are dropped. The
client's file name is never used on disk.
"""

from __future__ import annotations

import io
import os
import uuid

from flask import current_app
from PIL import Image, UnidentifiedImageError
from werkzeug.datastructures import FileStorage

from app.common.errors import NotFound, ValidationFailed
from app.extensions import db
from app.modules.audit import service as audit
from app.modules.catalog.models import ProductImage
from app.modules.catalog.service import get_product, get_variant

ALLOWED_FORMATS = {
    "JPEG": ("jpg", "image/jpeg"),
    "PNG": ("png", "image/png"),
    "WEBP": ("webp", "image/webp"),
}
MAX_PIXELS = 40_000_000
MAX_SIDE = 4000


def upload_dir() -> str:
    path = os.path.join(current_app.config["UPLOAD_DIR"], "products")
    os.makedirs(path, exist_ok=True)
    return path


def public_url(image: ProductImage) -> str:
    return f"/media/products/{image.file_name}"


def _decode(raw: bytes) -> Image.Image:
    try:
        # Only the allowed decoders are tried, so other formats (TIFF, PSD, ...) are never
        # parsed at all.
        formats = list(ALLOWED_FORMATS)
        with Image.open(io.BytesIO(raw), formats=formats) as probe:
            probe.verify()
        image = Image.open(io.BytesIO(raw), formats=formats)
        if image.format not in ALLOWED_FORMATS:
            raise ValidationFailed(
                "Only JPEG, PNG and WebP images are allowed", code="bad_image_type"
            )
        if image.width * image.height > MAX_PIXELS:
            raise ValidationFailed("Image is too large", code="image_too_large")
        image.load()
        return image
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValidationFailed("File is not a valid image", code="bad_image") from exc


def save_upload(
    product_id: int, file: FileStorage | None, alt_text: str, variant_id: int | None
) -> ProductImage:
    product = get_product(product_id)
    if variant_id is not None and get_variant(variant_id).product_id != product.id:
        raise ValidationFailed("Variant does not belong to this product")
    if file is None:
        raise ValidationFailed("Attach the image as the 'file' form field", code="file_missing")
    raw = file.read(current_app.config["MAX_UPLOAD_BYTES"] + 1)
    if len(raw) > current_app.config["MAX_UPLOAD_BYTES"]:
        raise ValidationFailed("Image is larger than the upload limit", code="image_too_large")
    image = _decode(raw)
    fmt = image.format or ""
    ext, content_type = ALLOWED_FORMATS[fmt]
    if fmt == "JPEG" and image.mode not in ("RGB", "L"):
        image = image.convert("RGB")
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    name = f"{uuid.uuid4().hex}.{ext}"
    out = io.BytesIO()
    image.save(out, format=fmt)  # re-encode without EXIF or extra chunks
    with open(os.path.join(upload_dir(), name), "wb") as fh:
        fh.write(out.getvalue())
    position = len(product.images)
    record = ProductImage(
        product_id=product.id,
        variant_id=variant_id,
        file_name=name,
        content_type=content_type,
        alt_text=alt_text[:200],
        position=position,
        width=image.width,
        height=image.height,
    )
    db.session.add(record)
    db.session.flush()
    audit.record("product_image.added", "product", product.id, {"image_id": record.id})
    db.session.commit()
    return record


def delete_image(image_id: int) -> None:
    image = db.session.get(ProductImage, image_id)
    if image is None:
        raise NotFound("Image not found")
    path = os.path.join(upload_dir(), image.file_name)
    audit.record("product_image.deleted", "product", image.product_id, {"image_id": image.id})
    db.session.delete(image)
    db.session.commit()
    if os.path.isfile(path):
        os.remove(path)
