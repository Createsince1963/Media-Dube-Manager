# -*- coding: utf-8 -*-
"""Domänen-Modelle (Dataklassen). Die DB bleibt Source of Truth —
diese Objekte sind transportfähig zwischen Repositories, Scan und GUI."""
from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Any


class MediaKind(str, enum.Enum):
    IMAGE = "image"
    VIDEO = "video"


class FileStatus(str, enum.Enum):
    PRESENT = "present"
    MISSING = "missing"
    REMOVED = "removed"      # moved away by the user, can be undone


class ScanStatus(str, enum.Enum):
    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ScanPhase(str, enum.Enum):
    ENUMERATE = "enumerate"
    HASH = "hash"
    PHASH = "phash"
    VIDEO = "video"
    GROUP = "group"


class DuplicateCategory(str, enum.Enum):
    A_EXACT = "A"        # identisch (SHA-256)
    B_IDENTICAL = "B"    # perceptual identisch
    C_SIMILAR = "C"      # ähnlich
    D_VIDEO = "D"        # Video-Fingerprint
    E_MANUAL = "E"       # manuell zusammengeführt


class DecisionKind(str, enum.Enum):
    KEEP_ORIGINAL = "keep_original"
    KEEP_MANUAL = "keep_manual"
    MOVE = "move"
    COPY = "copy"
    DELETE = "delete"
    IGNORE = "ignore"


@dataclass
class Source:
    id: int | None
    label: str
    root_path: str
    volume_serial: int = 0
    volume_label: str = ""
    priority: int = 1           # 1 = höchstes Gewicht bei Original-Wahl
    active: bool = True
    file_count: int = 0
    byte_count: int = 0
    last_scan_job_id: int | None = None
    added_at: str = ""


@dataclass
class MediaFile:
    id: int | None
    source_id: int
    rel_path: str               # relativ zum Source-Wurzelverzeichnis
    full_path: str = field(default="", repr=False)
    kind: MediaKind = MediaKind.IMAGE
    size: int = 0
    mtime: float = 0.0
    width: int = 0
    height: int = 0
    duration_s: float = 0.0
    status: FileStatus = FileStatus.PRESENT
    first_seen_job: int | None = None
    last_scan_job: int | None = None
    thumb_key: str = ""


@dataclass
class ScanJob:
    id: int | None
    source_id: int | None       # None = alle Quellen
    status: ScanStatus = ScanStatus.PENDING
    phase: ScanPhase = ScanPhase.ENUMERATE
    cursor_path: str = ""       # Fortschritt/Resume
    files_found: int = 0
    files_hashed: int = 0
    files_error: int = 0
    started_at: str = ""
    finished_at: str = ""
    cancel_requested: bool = False


@dataclass
class DuplicateGroup:
    id: int | None
    category: DuplicateCategory
    fingerprint: str = ""       # sha256 / phash / video-fp
    original_file_id: int | None = None
    members: list[MediaFile] = field(default_factory=list)
    decision: DecisionKind | None = None
    ai_rationale: str = ""
    created_at: str = ""


@dataclass
class UserDecision:
    id: int | None
    group_id: int
    file_id: int
    kind: DecisionKind
    original_file_id: int | None = None
    created_at: str = ""
    note: str = ""


@dataclass
class ScanError:
    file_id: int | None
    path: str
    stage: str                  # enumerate | sha256 | phash | video | group
    message: str
    code: str = ""