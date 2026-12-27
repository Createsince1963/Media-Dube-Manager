# -*- coding: utf-8 -*-
"""LSH Pigeonhole: 8 Bilder mit gepaartem Hamming ≤ 7 finden sich als
Kandidaten; fremde nicht."""
from __future__ import annotations

import random

import numpy as np
import pytest
from PIL import Image

from app.core.models import DuplicateCategory, MediaKind
from app.duplicates.lsh import CandidatePair, group_candidates
from app.duplicates.phash import hamming64
from app.scanner.walker import attach_source


def _seed_pair(repos, tmp_path, name_a: str, name_b: str,
               hash_a: int, hash_b: int, source_id: int) -> tuple[int, int]:
    """Zwei Media-Dateien mit direkten phash-Werten indizieren."""
    ids = []
    for name, h in ((name_a, hash_a), (name_b, hash_b)):
        fid, _, _ = repos.media.upsert(
            source_id, name, f"/virtual/{name}", MediaKind.IMAGE, 100, 0.0)
        repos.phash.set(fid, h, h)
        repos.lsh.replace_bands(fid, h)
        ids.append(fid)
    return tuple(ids)


class TestBandsOf:
    def test_eight_bands_byte_order(self):
        from app.database.repositories import LshRepo
        ph = 0x0102030405060708
        bands = LshRepo.bands_of(ph)
        assert bands == [0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08]

    def test_roundtrip(self):
        from app.database.repositories import LshRepo
        ph = 0xDEADBEEFCAFEBABE
        bands = LshRepo.bands_of(ph)
        back = 0
        for b in bands:
            back = (back << 8) | b
        assert back == ph


class TestPigeonhole:
    def test_paired_found(self, repos, config, tmp_path):
        """8 Bilder, 4 Paare mit Hamming ≤ 7 → alle 4 Paare Kandidaten."""
        src = attach_source(repos, "S", str(tmp_path))
        rng = random.Random(1234)
        found_pairs = 0
        for k in range(4):
            base = rng.getrandbits(64)
            # 1..7 Bits kippen (auf 8 Bänder verteilt → ein Band bleibt gleich)
            flip = rng.sample(range(64), 7)
            other = base
            for bit in flip:
                other ^= 1 << bit
            fa, fb = _seed_pair(repos, tmp_path,
                                f"p{k}_a.png", f"p{k}_b.png", base, other,
                                src.id)
            assert hamming64(base, other) <= 7

        pairs = group_candidates(repos, config)
        # Verifikation über Distanz: alle gefundenen Paare ≤ similar_max
        for p in pairs:
            assert p.hamming <= int(config.get("similar_max_hamming", 10))
        assert len(pairs) >= 4

    def test_foreign_not_paired(self, repos, config, tmp_path):
        """Zwei sehr verschiedene Bilder → kein Kandidatenpaar."""
        src = attach_source(repos, "S", str(tmp_path))
        a, b = 0x0000000000000000, 0xFFFFFFFFFFFFFFFF
        _seed_pair(repos, tmp_path, "a.png", "b.png", a, b, src.id)
        pairs = group_candidates(repos, config)
        assert pairs == []

    def test_already_grouped_excluded(self, repos, config, tmp_path):
        src = attach_source(repos, "S", str(tmp_path))
        base = 0xA5A5A5A5A5A5A5A5
        other = base ^ 0x3
        fa, fb = _seed_pair(repos, tmp_path, "a.png", "b.png", base, other,
                            src.id)
        before = group_candidates(repos, config)
        assert len(before) == 1
        repos.groups.create(DuplicateCategory.B_IDENTICAL,
                            f"{base:016x}", [fa, fb])
        after = group_candidates(repos, config)
        assert after == []

    def test_max_hamming_override(self, repos, config, tmp_path):
        src = attach_source(repos, "S", str(tmp_path))
        base = 0x1234567890ABCDEF
        other = base ^ 0xF0       # Hamming 4
        _seed_pair(repos, tmp_path, "a.png", "b.png", base, other, src.id)
        pairs = group_candidates(repos, config, max_hamming=3)
        assert pairs == []
        pairs2 = group_candidates(repos, config, max_hamming=4)
        assert len(pairs2) == 1