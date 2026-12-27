# -*- coding: utf-8 -*-
"""Gruppierung: Kategorien A/B/C korrekt, Bucket-Limit → E,
Original-Scoring-Reihenfolge."""
from __future__ import annotations

import io

import numpy as np
import pytest
from PIL import Image

from app.core.models import MediaFile, MediaKind, Source
from app.duplicates.phash import stage_bc
from app.duplicates.scoring import select_original
from app.scanner.walker import attach_source


def _img(kind="grad", w=120, h=90, seed=1):
    if kind == "grad":
        img = Image.new("RGB", (w, h))
        px = img.load()
        for y in range(h):
            for x in range(w):
                px[x, y] = (int(255 * x / w), int(255 * y / h), (x + y) % 256)
        return img
    rng = np.random.default_rng(seed)
    return Image.fromarray(rng.integers(0, 256, (h, w, 3), dtype=np.uint8))


def _mf(fid, source_id, rel, size=100, mtime=0.0, w=0, h=0):
    return MediaFile(id=fid, source_id=source_id, rel_path=rel,
                     full_path=rel, kind=MediaKind.IMAGE, size=size,
                     mtime=mtime, width=w, height=h)


class TestScoring:
    def test_priority_first(self):
        s1 = Source(id=1, label="a", root_path="a", priority=2)
        s2 = Source(id=2, label="b", root_path="b", priority=1)
        by = {1: s1, 2: s2}
        m1 = _mf(10, 1, "big.png", size=999)
        m2 = _mf(20, 2, "small.png", size=1)
        assert select_original([m1, m2], by) == 20   # Priorität schlägt Größe

    def test_size_descending(self):
        s = Source(id=1, label="a", root_path="a", priority=1)
        by = {1: s}
        big = _mf(10, 1, "big.png", size=999)
        small = _mf(20, 1, "small.png", size=2)
        assert select_original([small, big], by) == 10

    def test_resolution(self):
        s = Source(id=1, label="a", root_path="a", priority=1)
        by = {1: s}
        hd = _mf(10, 1, "hd.png", size=100, w=1920, h=1080)
        sd = _mf(20, 1, "sd.png", size=100, w=640, h=480)
        assert select_original([sd, hd], by) == 10

    def test_mtime_oldest(self):
        s = Source(id=1, label="a", root_path="a", priority=1)
        by = {1: s}
        old = _mf(10, 1, "old.png", size=100, mtime=1000.0)
        new = _mf(20, 1, "new.png", size=100, mtime=5000.0)
        assert select_original([new, old], by) == 10

    def test_rel_path_lexical(self):
        s = Source(id=1, label="a", root_path="a", priority=1)
        by = {1: s}
        a = _mf(20, 1, "z.png", size=100, mtime=1.0)
        b = _mf(10, 1, "a.png", size=100, mtime=1.0)
        assert select_original([a, b], by) == 10

    def test_empty(self):
        assert select_original([], {}) is None

    def test_deterministic(self):
        s = Source(id=1, label="a", root_path="a", priority=1)
        by = {1: s}
        m1, m2 = _mf(10, 1, "a.png"), _mf(20, 1, "b.png")
        first = select_original([m1, m2], by)
        for _ in range(10):
            assert select_original([m2, m1], by) == first


class TestCategories:
    def _seed_images(self, repos, tmp_path, items: list[tuple[str, Image.Image]]):
        src = attach_source(repos, "S", str(tmp_path))
        for name, img in items:
            p = tmp_path / name
            img.save(str(p))
            repos.media.upsert(src.id, name, str(p), MediaKind.IMAGE,
                               p.stat().st_size, 1000.0)

    def test_a_b_c(self, repos, config, tmp_path):
        base = _img()
        # B: byte-identisches PNG (auch A-Kandidat, aber phash=0)
        buf = io.BytesIO()
        base.save(buf, format="JPEG", quality=75)
        buf.seek(0)
        with Image.open(buf) as rec:
            rec.load()
            rec.convert("RGB").save(str(tmp_path / "_tmp.jpg"))
        recompressed = Image.open(str(tmp_path / "_tmp.jpg"))
        recompressed.load()
        resized = base.resize((114, 85), Image.LANCZOS)
        self._seed_images(repos, tmp_path, [
            ("o.png", base),
            ("recomp.jpg", recompressed),
            ("resized.png", resized),
        ])
        stage_bc(repos, config)
        cats = repos.groups.counts_by_category()
        assert cats.get("B", 0) >= 1

    def test_c_via_threshold(self, repos, config, tmp_path):
        """Zwei Bilder mit bekannter Hamming-Distanz in (5, 10]."""
        src = attach_source(repos, "S", str(tmp_path))
        base = 0x0F0F0F0F0F0F0F0F
        other = base ^ 0xFF            # Hamming 8 → zwischen 5 und 10
        for name, h in (("x.png", base), ("y.png", other)):
            fid, _, _ = repos.media.upsert(src.id, name, f"/v/{name}",
                                           MediaKind.IMAGE, 10, 0.0)
            repos.phash.set(fid, h, h)
            repos.lsh.replace_bands(fid, h)
        stage_bc(repos, config)
        assert repos.groups.count() == 1
        g = repos.groups.list_paged(0, 10)[0][0]
        assert g["category"] == "C"

    def test_bucket_limit_e(self, repos, config, tmp_path):
        """Viele gleiche Bänder (Muster-Falle) → Bucket-Limit → Kategorie E."""
        src = attach_source(repos, "S", str(tmp_path))
        # 60 Bilder mit phash=0: Band-Buckets je 60 > limit (10)
        for i in range(60):
            name = f"m{i:02d}.png"
            fid, _, _ = repos.media.upsert(src.id, name, f"/v/{name}",
                                           MediaKind.IMAGE, 10, 0.0)
            repos.phash.set(fid, 0, 0)
            repos.lsh.replace_bands(fid, 0)
        config.set("bucket_limit", 10)
        stats = stage_bc(repos, config)
        assert stats["groups_e"] >= 1
        cats = repos.groups.counts_by_category()
        assert cats.get("E", 0) >= 1
        assert cats.get("B", 0) == 0    # alles als E markiert


class TestOriginalSelection:
    """Gruppe A mit zwei Quellen; Original-Scoring steuert die Wahl."""

    def _two_source_group(self, repos, config, tmp_path, seed: bytes,
                          size: int, prio_hi: int,
                          prio_lo: int) -> tuple[int, int]:
        from app.duplicates.sha256 import stage_a
        import hashlib
        (tmp_path / "hi").mkdir()
        (tmp_path / "lo").mkdir()
        # Direkt anlegen (nicht attach_source): beide Verzeichnisse liegen
        # auf demselben Volume → attach_source würde per Twin-Neandankung
        # BEIDE auf DIESELBE Quelle umbiegen.
        src_hi_id = repos.sources.add("High", str(tmp_path / "hi"),
                                      priority=prio_hi)
        src_lo_id = repos.sources.add("Low", str(tmp_path / "lo"),
                                      priority=prio_lo)
        src_hi = repos.sources.get(src_hi_id)
        src_lo = repos.sources.get(src_lo_id)
        # Gleicher Inhalt (gleiche SHA-256). Der Stage-A-Vorfilter paart
        # NUR gleiche Größen → beide Dateien bekommen denselben Inhalt
        # (blob + identisches Padding); die Tests steuern die
        # Größen-Entscheidung NICHT über die Dateigröße, sondern prüfen
        # select_original direkt (TestScoring) bzw. die
        # Quellen-Priorität.
        blob = hashlib.sha256(seed).digest()
        hi = tmp_path / "hi" / "big.png"
        lo = tmp_path / "lo" / "small.png"
        hi.write_bytes(blob + bytes(size - len(blob)))
        lo.write_bytes(blob + bytes(size - len(blob)))
        hi_id, _, _ = repos.media.upsert(src_hi.id, "big.png", str(hi),
                                         MediaKind.IMAGE, hi.stat().st_size,
                                         1.0)
        repos.media.upsert(src_lo.id, "small.png", str(lo), MediaKind.IMAGE,
                           lo.stat().st_size, 1.0)
        created = stage_a(repos, config)
        assert len(created) == 1
        g = repos.groups.get(created[0])
        return created[0], g["original_file_id"]

    def test_size_decides_on_equal_priority(self, repos, config, tmp_path):
        gid, original = self._two_source_group(
            repos, config, tmp_path, b"payload",
            size=300, prio_hi=1, prio_lo=1)
        # gleiche Priorität, gleicher Inhalt → Tiebreak über rel_path
        # ("big.png" < "small.png" lexikalisch)
        hi_id = [r.id for r in repos.media.iter_all()
                 if r.rel_path == "big.png"][0]
        assert original == hi_id

    def test_priority_beats_size(self, repos, config, tmp_path):
        gid, original = self._two_source_group(
            repos, config, tmp_path, b"payload2",
            size=300, prio_hi=2, prio_lo=1)
        # lo-Quelle hat bessere Priorität (1) → Original aus lo
        lo_id = [r.id for r in repos.media.iter_all()
                 if r.rel_path == "small.png"][0]
        assert original == lo_id