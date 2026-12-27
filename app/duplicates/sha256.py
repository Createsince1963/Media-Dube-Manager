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

_CANCEL_EVERY = 1            # Dateien zwischen zwei Cancel-Prüfungen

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


def stage_a(repos: Repositories, config: AppConfig,
            job_id: int | None = None,
            on_progress: ProgressFn | None = None) -> list[int]:
    """Stufe A: gleiche Größe → Partial-Vorfilter → Vollhash → Kategorie A.

    - Alle present-Dateien ohne Vollhash werden gehasht (Hash-Caching).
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
    todo = list(repos.hashes.iter_unhashed())
    total = len(todo)
    done = 0
    broken: set[int] = set()
    for i, fid in enumerate(todo):
        if job_id is not None and i % _CANCEL_EVERY == 0:
            job = repos.jobs.get(job_id)
            if job and job.cancel_requested:
                cancel_requested = True
                break
        mf = repos.media.get(fid)
        if mf is None:
            continue
        part, full = hash_file(fid, mf.full_path, mf.size, repos, config)
        if full:
            done += 1
            if on_progress is not None:
                on_progress(done, total)
        else:
            broken.add(fid)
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
