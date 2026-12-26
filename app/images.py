"""Accept only real pictures, and never keep the original bytes: re-encoding drops hidden data and location info."""
import io
import warnings
from pathlib import Path

from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = 40_000_000   # stops tiny files that unpack into gigabytes
FORMATS = ("PNG", "JPEG", "WEBP", "GIF")
MAX_W, MAX_H = 1600, 6000


class NotAnImage(ValueError):
    pass


def looks_like_image(data: bytes) -> bool:
    return data[:8] == b"\x89PNG\r\n\x1a\n" or data[:3] == b"\xff\xd8\xff" or data[:4] == b"GIF8" \
        or (data[:4] == b"RIFF" and data[8:12] == b"WEBP") or data[4:8] == b"ftyp"


def save_jpeg(data: bytes, target: Path):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data), formats=FORMATS) as im:
                im = ImageOps.exif_transpose(im)
                if im.mode in ("RGBA", "LA", "P", "PA"):
                    im = im.convert("RGBA")
                    flat = Image.new("RGB", im.size, "white")
                    flat.paste(im, mask=im.getchannel("A"))
                    im = flat
                im = im.convert("RGB")
                im.thumbnail((MAX_W, MAX_H), Image.Resampling.LANCZOS)
                part = target.with_suffix(".part")
                im.save(part, "JPEG", quality=82, optimize=True)
        part.replace(target)
    except Exception as e:   # Pillow raises many kinds of error on hostile files; all mean the same thing here
        raise NotAnImage("That picture could not be read (PNG, JPEG, WebP and GIF work).") from e


def save_cover(folder: Path, clip_id: str, focus: str):
    """Cut the page's main picture out of the screenshot. focus is "left,top,width,height" as parts of 1.
    Only decoration, so anything odd means no cover rather than an error."""
    try:
        x, y, w, h = (float(n) for n in focus.split(","))
        if not (0 <= x < 1 and 0 <= y < 1 and 0.05 <= w <= 1 and 0.05 <= h <= 1):
            return
        with Image.open(folder / f"{clip_id}.jpg") as im:
            box = (round(x * im.width), round(y * im.height), round(min(x + w, 1) * im.width), round(min(y + h, 1) * im.height))
            part = folder / f"{clip_id}-cover.part"
            im.crop(box).save(part, "JPEG", quality=85, optimize=True)
        part.replace(folder / f"{clip_id}-cover.jpg")
    except (ValueError, OSError, SystemError):
        return
