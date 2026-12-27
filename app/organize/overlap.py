# -*- coding: utf-8 -*-
"""Source folders that cover the same files (same folder or nested)."""
from __future__ import annotations

import os


def _key(path: str) -> str:
    return os.path.normcase(os.path.normpath(path)).rstrip(os.sep) + os.sep


def overlaps(a: str, b: str) -> bool:
    first, second = _key(a), _key(b)
    return first.startswith(second) or second.startswith(first)


def same_folder(a: str, b: str) -> bool:
    return _key(a) == _key(b)


def overlapping_ids(sources) -> set[int]:
    return {s.id for s in sources
            if any(o.id != s.id and overlaps(s.root_path, o.root_path)
                   for o in sources)}
