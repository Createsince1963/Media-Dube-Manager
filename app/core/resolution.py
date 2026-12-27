# -*- coding: utf-8 -*-
"""Pixel size of a media file. The database holds it for videos only."""
from __future__ import annotations

from functools import lru_cache

from PIL import Image

from app.core.i18n import tr

# Pillow's own warning limit: larger images cost much memory.
OVERSIZE_PIXELS = 89_478_485

# Same policy as duplicates/phash.py: large photos of the own library are not a threat.
Image.MAX_IMAGE_PIXELS = None


@lru_cache(maxsize=200_000)
def _image_size(path: str, mtime: float) -> tuple[int, int]:
    try:
        with Image.open(path) as image:       # reads the header only
            return image.size
    except Exception:  # noqa: BLE001 - missing or broken file
        return 0, 0


def size_of(media) -> tuple[int, int]:
    """(width, height), (0, 0) if unknown."""
    if media.width and media.height:
        return media.width, media.height
    if media.kind.value != "image":
        return 0, 0
    return _image_size(media.full_path, media.mtime)


def pixels(media) -> int:
    width, height = size_of(media)
    return width * height


def text(media) -> str:
    width, height = size_of(media) if media else (0, 0)
    return f"{width} × {height}{oversize_note(width, height)}" if width else "–"


def oversize_note(width: int, height: int) -> str:
    """Warning suffix for oversized pictures, else empty."""
    if width * height <= OVERSIZE_PIXELS:
        return ""
    return f" ⚠ {tr('Übergröße')} ({width * height / 1e6:.0f} MP)"
