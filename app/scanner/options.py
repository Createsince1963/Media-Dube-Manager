"""Limits for one scan run, so that large collections can be done in batches."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ScanOptions:
    kind: str = ""     # "" = images and videos, "image", "video"
    limit: int = 0     # max. new or changed files per run, 0 = all
    folder: str = ""   # only this folder (inside a source), "" = whole source
