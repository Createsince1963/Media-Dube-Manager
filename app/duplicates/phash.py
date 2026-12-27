# -*- coding: utf-8 -*-
"""Stufen B/C — perzeptuelle Bild-Hashes, NATIV (Pillow + numpy).

dHash (8×9 Graustufen, horizontaler Gradient, 64 Bit) und
pHash (32×32 Grau → DCT-II → tiefes 8×8 ohne DC → Median → 64 Bit) —
beide als unsigned 64-Bit-Integers. Keine imagehash-Dependency.

``stage_bc`` berechnet fehlende Hashes, indiziert LSH-Bänder und paart:
  One group per motif (see ``_cluster``):
  all members ≤ identical_max_hamming from the leader → category B
  otherwise ≤ similar_max_hamming                      → category C
  more members than bucket_limit                       → category E
"""
from __future__ import annotations

import logging
import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image

from app.core import resolution
from app.core.config import AppConfig
from app.core.models import DuplicateCategory, ScanStatus, ScanPhase
from app.database.repositories import Repositories
from app.duplicates.groups import sync_groups

Image.MAX_IMAGE_PIXELS = None     # große Aufnahmen nicht hart blockieren

_CANCEL_EVERY = 32
log = logging.getLogger("phash")


# ------------------------------------------------------------------ Hashes
def _to_gray(img: Image.Image, size: tuple[int, int]) -> np.ndarray:
    """Graustufen-Array (float64) der Zielgröße."""
    g = img.convert("L").resize(size, Image.LANCZOS)
    return np.asarray(g, dtype=np.float64)


def dhash(img: Image.Image) -> int:
    """dHash 64 Bit: 9×8-Graustufen, horizontaler Gradient (links < rechts).

    Bit = 1 wenn Pixel(x+1,y) > Pixel(x,y). Reihenfolge: Zeile für Zeile,
    höchstes Bit zuerst (MSB-first im unsigned 64-Bit-Int).
    """
    a = _to_gray(img, (9, 8))
    grad = a[:, 1:] > a[:, :-1]
    bits = grad.flatten()
    value = 0
    for b in bits:
        value = (value << 1) | int(b)
    return value


def _dct_matrix(n: int) -> np.ndarray:
    """DCT-II-Matrix (orthonormal): X = C · x."""
    k = np.arange(n).reshape(-1, 1)
    i = np.arange(n).reshape(1, -1)
    c = np.cos(np.pi * (i + 0.5) * k / n)
    c *= np.sqrt(2.0 / n)
    c[0] *= 1.0 / np.sqrt(2.0)
    return c


def phash(img: Image.Image) -> int:
    """pHash 64 Bit: 32×32 Grau → 2D-DCT-II → tiefes 8×8 (DC ignoriert)
    → Schwellwert → Bits. MSB-first.

    Schwellwert: Mittelwert der 63 AC-Koeffizienten (DC zuerst verworfen).
    Der Median ist bei glatten Verläufen (Gradienten) dominiert von
    Winsternear null und kippt in die Rauschzone — JPEG-Umkompression
    verschiebt dann die Hälfte der Bits. Der Mittelwert trägt die
    Signatur der dominanten Achsen und ist gegenüber Helligkeit,
    JPEG und Resize stabil.
    """
    a = _to_gray(img, (32, 32))
    c = _dct_matrix(32)
    dct = c @ a @ c.T
    low = dct[:8, :8].flatten()          # DC am Anfang
    low = low[1:]                        # DC ignorieren → 63 Koeffizienten
    thr = low.mean()
    bits = low > thr
    value = 0
    for b in bits:
        value = (value << 1) | int(b)
    return value


def hamming64(a: int, b: int) -> int:
    """Hamming-Distanz zweier 64-Bit-Hashes (0..64)."""
    return int(((a & 0xFFFFFFFFFFFFFFFF) ^ (b & 0xFFFFFFFFFFFFFFFF))
               & 0xFFFFFFFFFFFFFFFF).bit_count()


def hash_image(path: str) -> tuple[int, int]:
    """(dhash, phash) of a file. No database access, safe in worker threads."""
    with Image.open(path) as img:
        width, height = img.size          # before draft() shrinks it
        if width * height > resolution.OVERSIZE_PIXELS:
            log.warning("Oversized image %d x %d (%.0f MP): %s",
                        width, height, width * height / 1e6, path)
        img.draft("RGB", (512, 512))    # JPEG: decode at reduced size
        img.load()
        return dhash(img), phash(img)


def _try_hash(path: str):
    try:
        return hash_image(path)
    except Exception as exc:            # noqa: BLE001 - reported per file
        return exc


def compute_for_file(file: MediaFile, config: AppConfig,
                     repos: Repositories) -> tuple[int, int] | None:
    """(dhash, phash) berechnen und in PhashRepo + LshRepo persistieren.

    Fehler pro Datei (kaputtes Bild, fehlt) → ErrorRepo(stage="phash") und
    None — kein Abbruch.
    """
    try:
        d, p = hash_image(file.full_path)
    except (OSError, ValueError) as exc:
        repos.errors.add(file.id, file.full_path, "phash", str(exc),
                         type(exc).__name__.lower())
        return None
    repos.phash.set(file.id, d, p)
    repos.lsh.replace_bands(file.id, p)
    return d, p


# ------------------------------------------------------------------ Stage B/C
def stage_bc(repos: Repositories, config: AppConfig,
             job_id: int | None = None,
             on_progress=None) -> dict[str, int]:
    """Stufen B/C: Hashes berechnen → LSH → Kandidaten → Gruppen.

    Cache: Images mit vorhandenem perceptual_hashes-Eintrag werden
    übersprungen (Bänder bleiben bestehen).

    Grouping: one group per motif, see ``_cluster``.

    Gibt Summary-Zähler zurück: {computed, groups_b, groups_c, groups_e}.
    """
    identical_max = int(config.get("identical_max_hamming", 5))
    similar_max = int(config.get("similar_max_hamming", 10))
    bucket_limit = int(config.get("bucket_limit", 50))

    # ------------------------------------------------------------ hashen
    computed = 0
    todo = repos.phash.unhashed_image_ids()
    total = len(todo)
    workers = max(1, int(config.get("workers", 4)))
    step = workers * 8
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for start in range(0, total, step):
            if job_id is not None:
                job = repos.jobs.get(job_id)
                if job and job.cancel_requested:
                    repos.jobs.set_status(job_id, ScanStatus.CANCELLED,
                                          ScanPhase.PHASH)
                    return {"computed": computed, "cancelled": True}
            files = [mf for mf in map(repos.media.get, todo[start:start + step])
                     if mf is not None]
            results = pool.map(_try_hash, [mf.full_path for mf in files])
            # the database is only touched in this thread
            for n, (mf, out) in enumerate(zip(files, results), start + 1):
                repos.jobs.tick("phash", n, total)
                if isinstance(out, Exception):
                    repos.errors.add(mf.id, mf.full_path, "phash", str(out),
                                     type(out).__name__.lower())
                    continue
                repos.phash.set(mf.id, *out)
                repos.lsh.replace_bands(mf.id, out[1])
                computed += 1
                if on_progress is not None:
                    on_progress(computed, total)

    if job_id is not None:
        repos.jobs.set_status(job_id, ScanStatus.RUNNING, ScanPhase.PHASH)

    # ------------------------------------------------------------ cluster
    stats: dict[str, int] = {"computed": computed, "groups_b": 0,
                             "groups_c": 0, "groups_e": 0}
    clusters, evaluated = _cluster(repos, identical_max, similar_max,
                                   bucket_limit, job_id)
    if clusters is None:
        repos.jobs.set_status(job_id, ScanStatus.CANCELLED, ScanPhase.PHASH)
        stats["cancelled"] = True
        return stats
    categories = {DuplicateCategory.B_IDENTICAL, DuplicateCategory.C_SIMILAR,
                  DuplicateCategory.E_MANUAL}
    for _gid, category in sync_groups(repos, clusters, categories, evaluated):
        stats[f"groups_{category.value.lower()}"] += 1
    return stats


def _cluster(repos: Repositories, identical_max: int, similar_max: int,
             bucket_limit: int, job_id: int | None):
    """One cluster per motif (leader clustering over LSH candidates).

    An image joins the nearest leader within ``similar_max``, otherwise it
    becomes a leader itself. Comparing with leaders only avoids chaining
    (a~b~c with a unlike c) and the quadratic number of pairs. Exact copies
    are represented by one file, they are covered by category A.

    Returns (clusters, evaluated file ids), or (None, set()) on cancel.
    """
    hashes = {fid: p & 0xFFFFFFFFFFFFFFFF
              for fid, _d, p in repos.phash.iter_all()}
    shas = {r[0]: r[1] for r in repos.con.execute(
        "SELECT file_id, sha256 FROM file_hashes WHERE sha256 != ''")}
    seen_sha: set[str] = set()
    bands: dict[tuple[int, int], list[int]] = {}
    members: dict[int, list[tuple[int, int]]] = {}
    for i, fid in enumerate(sorted(hashes)):
        if job_id is not None and i % _CANCEL_EVERY == 0:
            job = repos.jobs.get(job_id)
            if job and job.cancel_requested:
                return None, set()
        repos.jobs.tick("group", i + 1, len(hashes))
        sha = shas.get(fid)
        if sha is not None:
            if sha in seen_sha:
                continue
            seen_sha.add(sha)
        p = hashes[fid]
        keys = list(enumerate(repos.lsh.bands_of(p)))
        leaders = {lead for key in keys for lead in bands.get(key, ())}
        best = min(((hamming64(p, hashes[lead]), lead) for lead in leaders),
                   default=None)
        if best is not None and best[0] <= similar_max:
            members[best[1]].append((fid, best[0]))
            continue
        members[fid] = [(fid, 0)]
        for key in keys:
            bands.setdefault(key, []).append(fid)

    clusters = []
    for leader, items in members.items():
        if len(items) < 2:
            continue
        if len(items) > bucket_limit:          # suspiciously large: review
            category = DuplicateCategory.E_MANUAL
        elif max(h for _f, h in items) <= identical_max:
            category = DuplicateCategory.B_IDENTICAL
        else:
            category = DuplicateCategory.C_SIMILAR
        clusters.append((category, f"{hashes[leader]:016x}",
                         [f for f, _h in items]))
    return clusters, set(hashes)
