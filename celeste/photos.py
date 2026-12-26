"""Profile photos: every upload is decoded and re-saved, which also strips location data and anything hidden in the file."""
import io
import re
import secrets

from fastapi import UploadFile
from PIL import Image, ImageOps

from . import config

FOLDER = config.DATA_DIR / "photos"
MAX_BYTES, MAX_PIXELS, SIZE = 5_000_000, 40_000_000, 512
NAME = re.compile(r"[0-9a-f]{24}\.webp")


class BadPhoto(ValueError):
    pass


def save(upload: UploadFile) -> str:
    raw = upload.file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise BadPhoto("That photo is larger than 5 MB. Choose a smaller one.")
    try:
        img = Image.open(io.BytesIO(raw), formats=("JPEG", "PNG", "WEBP"))
        if img.width * img.height > MAX_PIXELS:
            raise BadPhoto("That photo has too many pixels. Choose a smaller one.")
        img = ImageOps.exif_transpose(img).convert("RGB")
        img = ImageOps.fit(img, (SIZE, SIZE), centering=(0.5, 0.35))  # faces sit above the middle
    except BadPhoto:
        raise
    except Exception:
        raise BadPhoto("We couldn't read that photo. Use a JPG, PNG or WebP file.") from None
    FOLDER.mkdir(exist_ok=True)
    name = secrets.token_hex(12) + ".webp"
    img.save(FOLDER / name, "WEBP", quality=84)
    return name


def delete(name: str) -> None:
    if name and NAME.fullmatch(name):
        (FOLDER / name).unlink(missing_ok=True)
