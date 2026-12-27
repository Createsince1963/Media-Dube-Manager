# -*- coding: utf-8 -*-
"""LSH — dünne, pipeline-nahe Gruppierungs-Helpers über LshRepo.

Der Kern (Bänder, Bucket-Indizes, Kandidaten-Abfragen) liegt in
``LshRepo`` (app/database/repositories.py). Dieses Modul liefert die
Paar-Gruppierungslogik:

  CandidatePair = (file_id_a, file_id_b, hamming)
  group_candidates(repos, config) → list[CandidatePair]

Vereinigung der Band-Buckets über alle gehashten Images (je Image nur
seine eigene Kandidatenmenge, cid > fid → jedes Paar genau einmal).
Paare, die bereits in einer DuplicateGroup (B/C) liegen, werden
nicht erneut geliefert (idempotente Wiederholung des Stage-Laufs).
"""
from __future__ import annotations

from dataclasses import dataclass

from app.core.config import AppConfig
from app.database.repositories import Repositories


@dataclass(frozen=True)
class CandidatePair:
    """Ein LSH-Kandidatenpaar mit vermessener Hamming-Distanz."""
    file_a: int
    file_b: int
    hamming: int


def hamming64(a: int, b: int) -> int:
    """Hamming-Distanz zweier 64-Bit-Hashes (0..64)."""
    from app.duplicates.phash import hamming64 as _h
    return _h(a, b)


def group_candidates(repos: Repositories, config: AppConfig,
                     max_hamming: int | None = None) -> list[CandidatePair]:
    """Alle LSH-Kandidatenpaare (Vereinigung der Band-Buckets).

    Nur Paare mit Hamming ≤ max_hamming (Default: similar_max_hamming aus
    der Config) und noch nicht gruppierter (kein gemeinsames
    duplicate_members-Paar). Deterministisch: aufsteigend nach (a, b).
    """
    limit = (int(max_hamming) if max_hamming is not None
             else int(config.get("similar_max_hamming", 10)))

    hashes: dict[int, int] = {}
    for fid, _d, p in repos.phash.iter_all():
        hashes[fid] = p

    paired: set[frozenset] = set()
    for r in repos.con.execute(
            "SELECT a.file_id, b.file_id FROM duplicate_members a"
            " JOIN duplicate_members b ON a.group_id=b.group_id"
            " AND a.file_id < b.file_id"):
        paired.add(frozenset((r[0], r[1])))

    out: list[CandidatePair] = []
    seen: set[frozenset] = set()
    for fid in sorted(hashes):
        p = hashes[fid]
        for cid in repos.lsh.find_candidates(p, exclude_file_id=fid):
            if cid < fid:
                continue
            pair = frozenset((fid, cid))
            if pair in seen or pair in paired:
                continue
            other = hashes.get(cid)
            if other is None:
                continue
            h = hamming64(p, other)
            if h <= limit:
                seen.add(pair)
                out.append(CandidatePair(fid, cid, h))
    out.sort(key=lambda pr: (pr.file_a, pr.file_b))
    return out