# -*- coding: utf-8 -*-
"""Folder and file name templates.

Tokens: [Y] year, [M] month, [D] day, [h] hour, [m] minute, [s] second,
[name] original file name without extension. All other text is literal, so
"[[Y]]" gives "[2025]".
"""
from __future__ import annotations

import re
from datetime import datetime

KEEP_STRUCTURE = "[Quellstruktur]"    # sub folders as in the source

FOLDER_PRESETS = (
    ("Jahr / Monat.Jahr", "[Y]\\[M].[Y]"),
    ("Nur Jahr", "[Y]"),
    ("Kein Unterordner", ""),
    ("Quellstruktur beibehalten", KEEP_STRUCTURE),
)
NAME_PRESETS = (
    ("Zeitstempel: [Jahr]Tag.Monat.(h.m.s)", "[[Y]][D].[M].([h].[m].[s])"),
    ("Sortierbar: Jahr-Monat-Tag_h-m-s", "[Y]-[M]-[D]_[h]-[m]-[s]"),
    ("Originalname behalten", "[name]"),
)

_TOKEN = re.compile(r"\[(name|Y|M|D|h|m|s)\]")
_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL",
             *(f"{p}{i}" for p in ("COM", "LPT") for i in range(1, 10))}


def expand(template: str, when: datetime, name: str) -> str:
    values = {"name": name, "Y": f"{when.year:04d}", "M": f"{when.month:02d}",
              "D": f"{when.day:02d}", "h": f"{when.hour:02d}",
              "m": f"{when.minute:02d}", "s": f"{when.second:02d}"}
    return _TOKEN.sub(lambda match: values[match.group(1)], template)


def clean_part(text: str) -> str:
    """One path component that Windows accepts."""
    text = _INVALID.sub("_", text).strip().rstrip(". ")
    if not text:
        return "_"
    if text.split(".")[0].upper() in _RESERVED:
        text = "_" + text
    return text


def folder_parts(template: str, when: datetime, name: str,
                 source_parts: list[str] | None = None) -> list[str]:
    result: list[str] = []
    for part in re.split(r"[\\/]+", template):
        if part.strip() == KEEP_STRUCTURE:
            result.extend(source_parts or [])    # existing names, unchanged
        elif part.strip():
            result.append(clean_part(expand(part, when, name)))
    return result


def file_name(template: str, when: datetime, name: str, ext: str) -> str:
    return clean_part(expand(template or "[name]", when, name)) + ext
