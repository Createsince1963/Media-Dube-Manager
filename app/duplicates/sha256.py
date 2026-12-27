# -*- coding: utf-8 -*-
"""Stage A — Exakte Dubletten über SHA-256.

Vorfilter-Kette (billig → teuer):
  1. gleiche Dateigröße (file_hashes.size)
  2. Partial-Hash: SHA-256 über die ersten UND letzten ``hash_block_mib`` MiB
  3. Vollhash (blockweise, mode "rb", niemals ganz laden)

Treffer (gleicher Voll-SHA-256, ≥ 2 Dateien) → DuplicateGroup Kategorie A;
das Original wählt ``scoring.select_original``.

Fortschritt: ScanJobRepo.update_progress(hashed=...), Cancel-Check je Datei.
Originaldateien werden ausschließlich mit mode "rb" geöffnet.
"""
from __future__ import annotations

import hashlib
import os
from typing import Callable

from app.core.config import AppConfig
from app.core.models import DuplicateCategory, ScanStatus, ScanPhase
from app.database.repositories import Repositories
from app.duplicates.groups import sync_groups

ProgressFn = Callable[[int, int], None]   # (processed, total)


def _block_size(config: AppConfig) -> int:
    return int(config.get("hash_block_mib", 4)) * 1024 * 1024


def partial_sha256(path: str, block_mib: int = 4) -> str:
    """SHA-256 über die ersten und letzten ``block_mib`` MiB (Vorfilter).

    Bei Dateien ≤ 2×block_mib ist das der komplette Inhalt. Mode nur "rb".
    """
    blk = block_mib * 1024 * 1024
    h = hashlib.sha256()
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        head = f.read(blk)
        h.update(head)
        if size > 2 * blk:
            f.seek(size - blk)
            tail = f.read(blk)
            h.update(tail)
        elif size > blk:
            # überlappender Bereich: Seek auf blk, Rest bis Ende
            f.seek(blk)
            h.update(f.read())
    return h.hexdigest()


def full_sha256(path: str, block_mib: int = 4) -> str:
    """SHA-256 über den kompletten Inhalt, blockweise (4 MiB Default)."""
    blk = block_mib * 1024 * 1024
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(blk)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def hash_file(file_id: int, path: str, size: int, repos: Repositories,
              config: AppConfig) -> tuple[str, str]:
    """Partial + Vollhash einer Datei berechnen und persistieren.

    Gibt (partial_sha256, full_sha256) zurück. Bei OSError (Datei weg/
    Permission) wird der Fehler pro Datei in ErrorRepo (stage="sha256")
    dokumentiert und ("", "") zurückgegeben — kein Abbruch.
    """
    blk_mib = int(config.get("hash_block_mib", 4))
    try:
        part = partial_sha256(path, blk_mib)
        repos.hashes.set_partial(file_id, size, part)
        full = full_sha256(path, blk_mib)
        repos.hashes.set_full(file_id, size, full)
        return part, full
    except OSError as exc:
        repos.errors.add(file_id, path, "sha256", str(exc),
                         type(exc).__name__.lower())
        return "", ""


# Only files whose size occurs more than once can have an exact duplicate.
_CANDIDATES = (
    "SELECT m.id, m.full_path, m.size, m.status, h.partial_sha256, h.sha256"
    " FROM media_files m LEFT JOIN file_hashes h ON h.file_id=m.id"
    " WHERE m.size IN (SELECT size FROM media_files GROUP BY size"
    " HAVING COUNT(*) > 1) ORDER BY m.id")


def _hash_candidates(repos: Repositories, config: AppConfig,
                     job_id: int | None,
                     on_progress: ProgressFn | None) -> tuple[int, bool]:
    """Hash in two passes: partial hash for equal sizes, full hash only for
    equal (size, partial hash). Returns (files read, cancelled)."""
    blk_mib = int(config.get("hash_block_mib", 4))
    read: set[int] = set()

    def cancelled() -> bool:
        if job_id is None:
            return False
        job = repos.jobs.get(job_id)
        return bool(job and job.cancel_requested)

    def failed(row, exc: OSError) -> None:
        repos.errors.add(row["id"], row["full_path"], "sha256", str(exc),
                         type(exc).__name__.lower())

    # pass 1: partial hashes
    todo = [r for r in repos.con.execute(_CANDIDATES).fetchall()
            if r["status"] == "present" and not r["partial_sha256"]]
    for i, row in enumerate(todo):
        if cancelled():
            repos.con.commit()
            return len(read), True
        repos.jobs.tick("partial", i + 1, len(todo))
        try:
            part = partial_sha256(row["full_path"], blk_mib)
        except OSError as exc:
            failed(row, exc)
            continue
        repos.hashes.set_partial(row["id"], row["size"], part)
        read.add(row["id"])
        # Up to two blocks the partial hash already covers the whole file.
        if row["size"] <= 2 * blk_mib * 1024 * 1024:
            repos.hashes.set_full(row["id"], row["size"], part)
        elif i % 200 == 199:
            repos.con.commit()
    repos.con.commit()

    # pass 2: full hashes where size and partial hash collide
    by_key: dict[tuple[int, str], list] = {}
    for row in repos.con.execute(_CANDIDATES).fetchall():
        if row["partial_sha256"]:
            key = (row["size"], row["partial_sha256"])
            by_key.setdefault(key, []).append(row)
    todo = [r for rows in by_key.values() if len(rows) >= 2 for r in rows
            if r["status"] == "present" and not r["sha256"]]
    for i, row in enumerate(todo):
        if cancelled():
            return len(read), True
        repos.jobs.tick("full", i + 1, len(todo))
        try:
            full = full_sha256(row["full_path"], blk_mib)
        except OSError as exc:
            failed(row, exc)
            continue
        repos.hashes.set_full(row["id"], row["size"], full)
        read.add(row["id"])
        if on_progress is not None:
            on_progress(i + 1, len(todo))
    return len(read), False


def stage_a(repos: Repositories, config: AppConfig,
            job_id: int | None = None,
            on_progress: ProgressFn | None = None) -> list[int]:
    """Stufe A: gleiche Größe → Partial-Vorfilter → Vollhash → Kategorie A.

    - Full hashes only for files that collide in size and partial hash
      (cached between runs).
    - Danach: je SHA-256-Gruppe mit ≥ 2 Mitgliedern eine DuplicateGroup
      (Kategorie A); bereits existente Gruppe mit gleichem Fingerprint wird
      nicht dupliziert.
    - Cancel-Check je Datei via ScanJobRepo.cancel_requested → Abbruch mit
      Phase HASH erhalten.

    Gibt die erzeugten Group-IDs zurück.
    """
    cancel_requested = False
    if job_id is not None:
        repos.jobs.set_status(job_id, ScanStatus.RUNNING, ScanPhase.HASH)

    # ------------------------------------------------------------ hashen
    done, cancel_requested = _hash_candidates(repos, config, job_id,
                                              on_progress)
    if job_id is not None:
        repos.jobs.update_progress(job_id, hashed=done)
    if cancel_requested:
        repos.jobs.set_status(job_id, ScanStatus.CANCELLED, ScanPhase.HASH)
        return []

    # ------------------------------------------------------------ group
    by_sha: dict[str, list[int]] = {}
    hashed: set[int] = set()
    for row in repos.con.execute(
            "SELECT file_id, sha256 FROM file_hashes WHERE sha256 != ''"):
        by_sha.setdefault(row["sha256"], []).append(row["file_id"])
        hashed.add(row["file_id"])
    clusters = [(DuplicateCategory.A_EXACT, sha, ids)
                for sha, ids in by_sha.items() if len(ids) >= 2]
    created = sync_groups(repos, clusters, {DuplicateCategory.A_EXACT}, hashed)
    return [gid for gid, _category in created]
