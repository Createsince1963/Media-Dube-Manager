# -*- coding: utf-8 -*-
"""Best available creation date of a media file (read-only)."""
from __future__ import annotations

import os
import re
import struct
from datetime import datetime, timedelta, timezone

from PIL import Image

AUTO, CREATED, MODIFIED, NAME = "auto", "created", "modified", "name"
# camera clock, summer time or time zone: up to this the file name is kept
NAME_TOLERANCE = timedelta(hours=2, minutes=1)
_NAME_PATTERNS = (
    # [2011]26.09.(07.27.50)
    re.compile(r"\[(?P<y>\d{4})\](?P<d>\d\d)\.(?P<m>\d\d)\."
               r"\((?P<H>\d\d)\.(?P<M>\d\d)\.(?P<S>\d\d)\)"),
    # IMG_20110926_072750, 2011-09-26 07.27.50
    re.compile(r"(?<!\d)(?P<y>(?:19|20)\d\d)[-_.]?(?P<m>\d\d)[-_.]?(?P<d>\d\d)"
               r"[ _T-]{1,3}(?P<H>\d\d)[-_.:h]?(?P<M>\d\d)[-_.:m]?(?P<S>\d\d)(?!\d)"),
)
_MP4_EPOCH_OFFSET = 2082844800          # seconds between 1904-01-01 and 1970-01-01


def _valid(value: datetime) -> bool:
    return 1980 <= value.year <= datetime.now().year + 1


def name_date(path: str) -> datetime | None:
    """Date and time written in the file name."""
    stem = os.path.basename(path)
    for pattern in _NAME_PATTERNS:
        match = pattern.search(stem)
        if match:
            try:
                value = datetime(*(int(match[k]) for k in "ymdHMS"))
            except ValueError:
                continue
            if _valid(value):
                return value
    return None


def _parse_exif(text) -> datetime | None:
    try:
        value = datetime.strptime(str(text)[:19], "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None
    return value if _valid(value) else None


def _exif_dates(path: str) -> tuple[datetime | None, datetime | None]:
    """(recording date, general date which editors may change)."""
    try:
        with Image.open(path) as image:
            exif = image.getexif()
            original = exif.get_ifd(0x8769).get(36867)
            general = exif.get(306)
    except Exception:  # noqa: BLE001 - missing or broken metadata
        return None, None
    return _parse_exif(original), _parse_exif(general)


def _mp4_date(path: str) -> datetime | None:
    """creation_time of the MP4 'mvhd' box (stored in UTC)."""
    try:
        end = os.path.getsize(path)
        with open(path, "rb") as handle:
            pos = 0
            while pos + 8 <= end:
                handle.seek(pos)
                size, kind = struct.unpack(">I4s", handle.read(8))
                header = 8
                if size == 1:
                    size, header = struct.unpack(">Q", handle.read(8))[0], 16
                if kind == b"moov":             # descend into the container
                    end, pos = (pos + size if size else end), pos + header
                    continue
                if kind == b"mvhd":
                    version = handle.read(4)[0]
                    raw = (struct.unpack(">Q", handle.read(8))[0] if version == 1
                           else struct.unpack(">I", handle.read(4))[0])
                    if not raw:
                        return None
                    value = datetime.fromtimestamp(
                        raw - _MP4_EPOCH_OFFSET, tz=timezone.utc
                    ).astimezone().replace(tzinfo=None)
                    return value if _valid(value) else None
                if size < header:
                    return None
                pos += size
    except (OSError, struct.error, ValueError, IndexError, OverflowError):
        return None
    return None


def _filesystem_times(path: str) -> tuple[float, float]:
    """(created, modified). On Windows st_ctime is the creation time."""
    st = os.stat(path)
    created = getattr(st, "st_birthtime", None)
    if created is None:
        created = st.st_ctime
    return created, st.st_mtime


def capture_date(path: str, mode: str = AUTO) -> datetime | None:
    """Date used for sorting.

    auto: recording date (EXIF / MP4); a date in the file name wins if both
    differ by at most NAME_TOLERANCE or there is no recording date. Then the
    general EXIF date, then the oldest file date.
    name: the date in the file name, else as auto.
    """
    try:
        created, modified = _filesystem_times(path)
    except OSError:
        return None
    if mode == CREATED:
        return datetime.fromtimestamp(created)
    if mode == MODIFIED:
        return datetime.fromtimestamp(modified)
    named = name_date(path)
    if mode == NAME and named:
        return named
    ext = os.path.splitext(path)[1].lower()
    recorded = general = None
    if ext in (".jpg", ".jpeg", ".png"):
        recorded, general = _exif_dates(path)
    elif ext in (".mp4", ".mov"):
        recorded = _mp4_date(path)
    if recorded:
        if named and abs(recorded - named) <= NAME_TOLERANCE:
            return named
        return recorded
    # copying resets the creation time on Windows: take the older one
    return named or general or datetime.fromtimestamp(min(created, modified))


def format_date(value: datetime | None) -> str:
    return value.strftime("%d.%m.%Y %H:%M") if value else "–"
