# -*- coding: utf-8 -*-
"""pHash/dHash: identisch → 0; resize/Recompression → klein;
verschieden → groß; deterministisch; stage_bc-Kategorien."""
from __future__ import annotations

import io
import os

import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.duplicates.phash import (compute_for_file, dhash, hamming64, phash,
                                  stage_bc)
from app.core.models import MediaKind
from app.scanner.walker import attach_source


def _gradient_img(w=120, h=90):
    img = Image.new("RGB", (w, h))
    px = img.load()
    for y in range(h):
        for x in range(w):
            px[x, y] = (int(255 * x / w), int(255 * y / h),
                        (x + y) % 256)
    return img


def _noise_img(seed=7, w=120, h=90):
    rng = np.random.default_rng(seed)
    return Image.fromarray(rng.integers(0, 256, (h, w, 3), dtype=np.uint8))


class TestDhash:
    def test_identical_zero(self):
        img = _gradient_img()
        assert dhash(img) == dhash(img)

    def test_roundtrip_png_jpeg(self):
        img = _gradient_img()
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=70)
        buf.seek(0)
        with Image.open(buf) as re:
            re.load()
            assert hamming64(dhash(img), dhash(re)) <= 5

    def test_resize_small(self):
        img = _gradient_img(200, 150)
        small = img.resize((190, 142), Image.LANCZOS)
        assert hamming64(dhash(img), dhash(small)) <= 5

    def test_different_large(self):
        a, b = _gradient_img(), _noise_img()
        assert hamming64(dhash(a), dhash(b)) >= 10

    def test_msb_first_64bit(self):
        v = dhash(_gradient_img())
        assert isinstance(v, int)
        assert 0 <= v <= 0xFFFFFFFFFFFFFFFF


class TestPhash:
    def test_identical_zero(self):
        img = _gradient_img()
        assert phash(img) == phash(img)

    def test_recompression_small(self):
        img = _gradient_img()
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=70)
        buf.seek(0)
        with Image.open(buf) as re:
            re.load()
            assert hamming64(phash(img), phash(re)) <= 5

    def test_brightness_robust(self):
        img = _gradient_img()
        arr = np.asarray(img).astype(np.int16) + 5
        bright = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
        assert hamming64(phash(img), phash(bright)) <= 5

    def test_different_large(self):
        a, b = _gradient_img(), _noise_img()
        assert hamming64(phash(a), phash(b)) >= 10

    def test_deterministic(self):
        img = _noise_img()
        assert phash(img) == phash(img)


class TestHamming64:
    def test_basic(self):
        assert hamming64(0, 0) == 0
        assert hamming64(0, 0xFFFFFFFFFFFFFFFF) == 64
        assert hamming64(0b1010, 0b1001) == 2


class TestComputeForFile:
    def test_persists_and_bands(self, repos, config, tmp_path):
        src = attach_source(repos, "S", str(tmp_path))
        p = tmp_path / "x.png"
        _gradient_img().save(str(p))
        from app.core.models import MediaFile
        mf = MediaFile(id=None, source_id=src.id, rel_path="x.png",
                       full_path=str(p), kind=MediaKind.IMAGE,
                       size=p.stat().st_size, mtime=0.0)
        fid, _, _ = repos.media.upsert(src.id, "x.png", str(p),
                                       MediaKind.IMAGE, mf.size, 0.0)
        mf.id = fid
        out = compute_for_file(mf, config, repos)
        assert out is not None
        d, p_ = out
        assert hamming64(d, d) == 0
        row = repos.phash.get(fid)
        assert row is not None
        bands = repos.con.execute(
            "SELECT COUNT(*) FROM lsh_bands WHERE file_id=?", (fid,)).fetchone()[0]
        assert bands == 8

    def test_broken_image_error(self, repos, config, tmp_path):
        src = attach_source(repos, "S", str(tmp_path))
        p = tmp_path / "junk.png"
        p.write_bytes(b"not a png at all")
        fid, _, _ = repos.media.upsert(src.id, "junk.png", str(p),
                                       MediaKind.IMAGE, 13, 0.0)
        from app.core.models import MediaFile
        mf = MediaFile(id=fid, source_id=src.id, rel_path="junk.png",
                       full_path=str(p), kind=MediaKind.IMAGE, size=13)
        out = compute_for_file(mf, config, repos)
        assert out is None
        errs, total = repos.errors.list_paged(0, 10, stage="phash")
        assert total == 1


class TestStageBc:
    def _seed(self, repos, tmp_path, imgs: list[tuple[str, Image.Image]]):
        src = attach_source(repos, "S", str(tmp_path))
        for name, img in imgs:
            p = tmp_path / name
            img.save(str(p))
            repos.media.upsert(src.id, name, str(p), MediaKind.IMAGE,
                               p.stat().st_size, 1000.0)

    def test_identical_and_similar(self, repos, config, tmp_path):
        base = _gradient_img()
        buf = io.BytesIO()
        base.save(buf, format="JPEG", quality=70)
        buf.seek(0)
        with Image.open(buf) as rec:
            rec.load()
            rec.save(str(tmp_path / "_tmp.jpg"))
        reloaded = Image.open(str(tmp_path / "_tmp.jpg"))
        reloaded.load()
        self._seed(repos, tmp_path, [
            ("o.png", base),
            ("recompressed.jpg", reloaded),
            ("resized.png", base.resize((114, 85), Image.LANCZOS)),
            ("far.png", _noise_img()),
        ])
        stats = stage_bc(repos, config)
        assert stats["computed"] == 4
        assert stats["groups_b"] >= 1
        # One group for the three variants of the motif, far.png stays out
        rows = repos.groups.list_paged(0, 10)[0]
        assert len(rows) == 1
        assert len(repos.groups.file_ids(rows[0]["id"])) == 3

    def test_cache_skips_existing(self, repos, config, tmp_path):
        base = _gradient_img()
        self._seed(repos, tmp_path, [("o.png", base), ("c.png", base)])
        s1 = stage_bc(repos, config)
        assert s1["computed"] == 2
        s2 = stage_bc(repos, config)
        assert s2["computed"] == 0
        # keine Doppel-Gruppe
        assert repos.groups.count() == s1["groups_b"] + s1["groups_c"]