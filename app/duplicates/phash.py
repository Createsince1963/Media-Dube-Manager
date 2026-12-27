# -*- coding: utf-8 -*-
"""Stufen B/C — perzeptuelle Bild-Hashes, NATIV (Pillow + numpy).

dHash (8×9 Graustufen, horizontaler Gradient, 64 Bit) und
pHash (32×32 Grau → DCT-II → tiefes 8×8 ohne DC → Median → 64 Bit) —
beide als unsigned 64-Bit-Integers. Keine imagehash-Dependency.

``stage_bc`` berechnet fehlende Hashes, indiziert LSH-Bänder und paart:
  Hamming ≤ identical_max_hamming → Kategorie B (visuell identisch)
  Hamming ≤ similar_max_hamming   → Kategorie C (ähnlich)
  Bucket-Limit überschritten      → Kandidat Kategorie E (Muster-Falle)
"""
from __future__ import annotations

import os

import numpy as np
from PIL import Image

from app.core.config import AppConfig
from app.core.models import DuplicateCategory, ScanStatus, ScanPhase
from app.database.repositories import Repositories
from app.duplicates.scoring import select_original

Image.MAX_IMAGE_PIXELS = None     # große Aufnahmen nicht hart blockieren

_CANCEL_EVERY = 32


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


def compute_for_file(file: MediaFile, config: AppConfig,
                     repos: Repositories) -> tuple[int, int] | None:
    """(dhash, phash) berechnen und in PhashRepo + LshRepo persistieren.

    Fehler pro Datei (kaputtes Bild, fehlt) → ErrorRepo(stage="phash") und
    None — kein Abbruch.
    """
    try:
        with Image.open(file.full_path) as img:
            img.load()
            d = dhash(img)
            p = phash(img)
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

    Kandidatenpaar (a, b) mit Hamming ≤ identical_max_hamming → Kategorie B;
    ≤ similar_max_hamming → Kategorie C. Ein Band-Bucket > bucket_limit →
    Kandidaten des Paares werden als Kategorie E markiert (Prüfung).
    Ein File-Paar landet nur in der besten Kategorie (A/B/C), die noch
    nicht in einer Gruppe existiert.

    Gibt Summary-Zähler zurück: {computed, groups_b, groups_c, groups_e}.
    """
    identical_max = int(config.get("identical_max_hamming", 5))
    similar_max = int(config.get("similar_max_hamming", 10))
    bucket_limit = int(config.get("bucket_limit", 50))

    # ------------------------------------------------------------ hashen
    computed = 0
    todo = repos.phash.unhashed_image_ids()
    total = len(todo)
    for i, fid in enumerate(todo):
        if job_id is not None and i % _CANCEL_EVERY == 0:
            job = repos.jobs.get(job_id)
            if job and job.cancel_requested:
                repos.jobs.set_status(job_id, ScanStatus.CANCELLED,
                                      ScanPhase.PHASH)
                return {"computed": computed, "cancelled": True}
        mf = repos.media.get(fid)
        if mf is None:
            continue
        out = compute_for_file(mf, config, repos)
        if out is not None:
            computed += 1
            if on_progress is not None:
                on_progress(computed, total)

    if job_id is not None:
        repos.jobs.set_status(job_id, ScanStatus.RUNNING, ScanPhase.PHASH)

    # ------------------------------------------------------------ paaren
    # Kandidaten-Sweep: je Image die LSH-Band-Buckets; nur Paare (fid, cid)
    # mit cid > fid werden betrachtet (jedes Paar genau einmal).
    hashes: dict[int, int] = {}
    for fid, _d, p in repos.phash.iter_all():
        hashes[fid] = p

    known_pairs: set[frozenset] = set()
    for r in repos.con.execute(
            "SELECT a.file_id, b.file_id FROM duplicate_members a"
            " JOIN duplicate_members b ON a.group_id=b.group_id"
            " AND a.file_id < b.file_id"):
        known_pairs.add(frozenset((r[0], r[1])))

    stats: dict[str, int] = {"computed": computed, "groups_b": 0,
                             "groups_c": 0, "groups_e": 0}
    sources_by_id = {s.id: s for s in repos.sources.list_all()}

    for fid in sorted(hashes):
        p = hashes[fid]
        candidates = repos.lsh.find_candidates(p, exclude_file_id=fid)
        for cid in candidates:
            if cid < fid:
                continue        # Paar wurde (cid, fid) bereits behandelt
            pair = frozenset((fid, cid))
            if pair in known_pairs:
                continue
            other = hashes.get(cid)
            if other is None:
                continue
            h = hamming64(p, other)
            if h <= identical_max:
                cat = DuplicateCategory.B_IDENTICAL
            elif h <= similar_max:
                cat = DuplicateCategory.C_SIMILAR
            else:
                continue
            # Bucket-Limit: Bucket-Explosion (Muster-Falle) → Kategorie E
            limited = repos.lsh.bucket_limit(p, bucket_limit,
                                             exclude_file_id=fid)
            if limited is None:
                cat = DuplicateCategory.E_MANUAL
            mf_a = repos.media.get(fid)
            mf_b = repos.media.get(cid)
            if mf_a is None or mf_b is None:
                continue
            original = select_original([mf_a, mf_b], sources_by_id)
            fingerprint = f"{p:016x}"
            repos.groups.create(cat, fingerprint, [fid, cid],
                                original_file_id=original)
            known_pairs.add(pair)
            if cat == DuplicateCategory.B_IDENTICAL:
                stats["groups_b"] += 1
            elif cat == DuplicateCategory.C_SIMILAR:
                stats["groups_c"] += 1
            else:
                stats["groups_e"] += 1
    return stats