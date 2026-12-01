"""
Helpers for converting uploaded images to WebP.
"""
import io
import os

from PIL import Image, ImageOps

WEBP_QUALITY = 40
# Formats we never convert (vector / already optimal).
SKIP_EXTENSIONS = {'.webp', '.svg', '.svgz', '.ico'}


def webp_name(name):
    """Return the storage path with its extension replaced by .webp."""
    base, _ = os.path.splitext(name)
    return f"{base}.webp"


def should_convert(name):
    _, ext = os.path.splitext(name or '')
    return ext.lower() not in SKIP_EXTENSIONS


def should_encode_upload(name):
    """
    New uploads: re-encode every raster image (including .webp) so all
    stored images end up at WEBP_QUALITY. Only vector/icon files are kept.
    """
    _, ext = os.path.splitext(name or '')
    return ext.lower() not in (SKIP_EXTENSIONS - {'.webp'})


def convert_to_webp(data, quality=WEBP_QUALITY):
    """
    Convert raw image bytes to WebP bytes.
    Raises an exception if the data is not an image Pillow can read.
    """
    with Image.open(io.BytesIO(data)) as img:
        out = io.BytesIO()
        if getattr(img, 'is_animated', False):
            img.save(out, format='WEBP', save_all=True, quality=quality, method=6)
        else:
            # Apply EXIF orientation so photos don't end up rotated.
            img = ImageOps.exif_transpose(img)
            if img.mode not in ('RGB', 'RGBA'):
                has_alpha = 'A' in img.getbands() or 'transparency' in img.info
                img = img.convert('RGBA' if has_alpha else 'RGB')
            img.save(out, format='WEBP', quality=quality, method=6)
        return out.getvalue()
