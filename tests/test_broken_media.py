# -*- coding: utf-8 -*-
"""Kaputte Medien: leere/truncated Dateien, nicht lesbare Datei, kaputtes
Bild, kaputtes Video — Fehler landen pro Datei in ErrorRepo (stage="sha256"/
"phash"/"video") statt Abbruch; der Rest der Pipeline läuft weiter."""
from __future__ import annotations

import os

import pytest

from app.duplicates.phash import compute_for_file, stage_bc
from app.duplicates.sha256 import hash_file, stage_a
from app.duplicates.video_fp import stage_d
from app.scanner.walker import attach_source, walk_source


def _mk(root: str, name: str, data: bytes) -> str:
    p = os.path.join(root, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    return p


class TestBrokenImage:
    def test_truncated_png_goes_to_error_repo(self, repos, config, tmp_path):
        """Truncated PNG: Enumeration ok, phash schlägt fehl → ErrorRepo
        (stage="phash"), andere Datei wird gehasht/gepaart."""
        from PIL import Image
        import io
        root = str(tmp_path / "src")
        buf = io.BytesIO()
        Image.new("RGB", (64, 64), (200, 30, 30)).save(buf, format="PNG")
        good = buf.getvalue()
        _mk(root, "good.png", good)
        _mk(root, "broken.png", good[: len(good) // 2])  # truncated

        src = attach_source(repos, "S", root)
        job = repos.jobs.create(src.id)
        walk_source(src, job, repos, config)
        assert repos.media.count() == 2

        stage_a(repos, config)
        stage_bc(repos, config)
        errs = repos.errors.count_by_stage()
        assert errs.get("phash", 0) >= 1
        # Stage-A (sha256) läuft für beide durch — beide sind valide Bytes.
        assert errs.get("sha256", 0) == 0

    def test_hash_file_missing_path_records_error(self, repos, config,
                                                   tmp_path):
        """hash_file auf fehlende Datei → ('', '') + ErrorRepo(stage="sha256")."""
        root = str(tmp_path / "src")
        _mk(root, "a.png", b"PNG" + b"x" * 100)
        src = attach_source(repos, "S", root)
        job = repos.jobs.create(src.id)
        walk_source(src, job, repos, config)
        fid = next(iter(repos.media.iter_all())).id

        # full_path weg (Datei nach Enumeration gelöscht).
        os.remove(os.path.join(root, "a.png"))
        mf = repos.media.get(fid)
        part, full = hash_file(fid, mf.full_path, mf.size, repos, config)
        assert part == "" and full == ""
        errs, total = repos.errors.list_paged(0, 10, stage="sha256")
        assert total == 1
        assert errs[0]["path"] == mf.full_path

    def test_stage_a_skips_broken_but_pairs_rest(self, repos, config,
                                                 tmp_path):
        """stage_a mit 3 Dateien (1 davon kaputt beim Hashen): 2 identische
        → A-Gruppe, kaputte → ErrorRepo."""
        root = str(tmp_path / "src")
        blob = b"A" * 300
        _mk(root, "a.png", blob)
        _mk(root, "b.png", blob)
        _mk(root, "broken.png", b"z" * 300)   # same size: gets hashed
        src = attach_source(repos, "S", root)
        job = repos.jobs.create(src.id)
        walk_source(src, job, repos, config)

        # "broken" wird vor dem Hashen gelöscht (Laufwerk-Wechsel simuliert).
        os.remove(os.path.join(root, "broken.png"))
        stage_a(repos, config)
        groups = repos.groups.count()
        assert groups == 1
        errs = repos.errors.count_by_stage()
        assert errs.get("sha256", 0) == 1

    def test_phash_error_per_file_no_abort(self, repos, config, tmp_path):
        """compute_for_file auf fehlende Datei → None + ErrorRepo(stage="phash")."""
        from app.core.models import MediaKind
        root = str(tmp_path / "src")
        _mk(root, "a.png", b"PNG" + b"x" * 100)
        src = attach_source(repos, "S", root)
        job = repos.jobs.create(src.id)
        walk_source(src, job, repos, config)
        fid = next(iter(repos.media.iter_all())).id
        os.remove(os.path.join(root, "a.png"))
        mf = repos.media.get(fid)
        out = compute_for_file(mf, config, repos)
        assert out is None
        errs, total = repos.errors.list_paged(0, 10, stage="phash")
        assert total == 1
        assert errs[0]["path"] == mf.full_path


class TestBrokenVideo:
    def test_broken_video_goes_to_error_repo(self, repos, config, tmp_path):
        """stage_d: Video, das ffmpeg nicht dekodieren kann → ErrorRepo
        (stage="video", decode_failed), kein Abbruch."""
        from app.core.models import MediaKind
        root = str(tmp_path / "src")
        _mk(root, "garbage.mp4", b"not a video at all" * 20)
        src = attach_source(repos, "S", root)
        job = repos.jobs.create(src.id)
        walk_source(src, job, repos, config)
        # Nur wenn ffmpeg verfügbar:
        if not config.ffmpeg_ok:
            pytest.importorskip("app.core.config")  # noqa: F401
            return
        summary = stage_d(repos, config)
        errs = repos.errors.count_by_stage()
        assert errs.get("video", 0) >= 1
        assert summary.get("hashed", 0) == 0

    def test_stage_d_groups_real_duplicates(self, repos, config, tmp_path):
        """stage_d: zwei identische testsrc2-Videos → 1 D-Gruppe (falls
        ffmpeg verfügbar)."""
        import subprocess
        root = str(tmp_path / "src")
        os.makedirs(root, exist_ok=True)
        if not config.ffmpeg_ok:
            pytest.skip("ffmpeg nicht verfügbar")
        base = "testsrc2=size=160x120:rate=10"
        for name in ("v1.mp4", "v2.mp4"):
            cmd = [config.ffmpeg_exe, "-v", "error", "-y",
                   "-f", "lavfi", "-i", base, "-t", "1",
                   "-c:v", "libx264", "-pix_fmt", "yuv420p",
                   os.path.join(root, name)]
            subprocess.run(cmd, capture_output=True, timeout=120)
        src = attach_source(repos, "S", root)
        job = repos.jobs.create(src.id)
        walk_source(src, job, repos, config)
        summary = stage_d(repos, config)
        assert summary.get("hashed", 0) == 2
        assert repos.groups.count() == 1
        assert repos.groups.count() >= 1
        row = repos.groups.list_paged(0, 10)[0][0]
        assert row["category"] == "D"
        assert len(repos.groups.file_ids(row["id"])) == 2