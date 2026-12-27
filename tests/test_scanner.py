# -*- coding: utf-8 -*-
"""Scanner: Enumeration, Ext-Filter, Resume-Cursor, Cancel, Fehler-Datei."""
from __future__ import annotations

import os

import pytest

from app.core.models import MediaKind
from app.scanner.walker import attach_source, walk_source


@pytest.fixture()
def tree(tmp_path):
    """Quellbaum: 3 Bilder (2 Ext-Varianten), 1 Video, Müll, Unterordner."""
    root = tmp_path / "src"
    (root / "sub" / "deep").mkdir(parents=True)
    (root / "a.png").write_bytes(b"PNG" + b"x" * 100)
    (root / "b.JPG").write_bytes(b"JPG" + b"y" * 200)       # Großschreibung
    (root / "sub" / "c.jpeg").write_bytes(b"JPG" + b"z" * 50)
    (root / "sub" / "deep" / "d.mp4").write_bytes(b"MP4" + b"w" * 300)
    (root / "notes.txt").write_text("kein Medium")
    (root / "sub" / "readme.md").write_text("kein Medium")
    return str(root)


@pytest.fixture()
def setup(repos, config, tree):
    src = attach_source(repos, "Test", tree)
    job_id = repos.jobs.create(src.id)
    return src, job_id


class TestEnumeration:
    def test_finds_all_media(self, repos, config, setup):
        src, job_id = setup
        res = walk_source(src, job_id, repos, config)
        assert res.found == 4
        assert res.new == 4
        assert res.errors == 0
        rows, total = repos.media.list_paged(0, 100)
        assert total == 4
        kinds = {r.rel_path: r.kind for r in rows}
        assert kinds["a.png"] is MediaKind.IMAGE
        assert kinds["b.JPG"] is MediaKind.IMAGE
        assert kinds["sub/c.jpeg"] is MediaKind.IMAGE
        assert kinds["sub/deep/d.mp4"] is MediaKind.VIDEO

    def test_ext_filter_case_insensitive(self, repos, config, setup):
        src, job_id = setup
        walk_source(src, job_id, repos, config)
        rels = {r.rel_path for r in repos.media.iter_all()}
        assert "b.JPG" in rels
        assert not any(p.endswith((".txt", ".md")) for p in rels)

    def test_no_duplicates_on_second_walk(self, repos, config, setup):
        src, job_id = setup
        walk_source(src, job_id, repos, config)
        res = walk_source(src, job_id, repos, config)
        assert res.found == 4
        assert res.new == 0
        assert repos.media.count() == 4

    def test_symlink_skipped(self, repos, config, tree, tmp_path):
        link = os.path.join(tree, "loop.png")
        try:
            os.symlink(os.path.join(tree, "a.png"), link)
        except OSError:
            pytest.skip("Symlink nicht erlaubt (kein Recht/Admin)")
        src, job_id = setup
        res = walk_source(src, job_id, repos, config)
        # a.png zählt einmal; der Link wird übersprungen
        assert res.found == 4
        rels = {r.rel_path for r in repos.media.iter_all()}
        assert "loop.png" not in rels

    def test_progress_callback(self, repos, config, setup):
        src, job_id = setup
        seen = []
        walk_source(src, job_id, repos, config,
                    on_progress=lambda fid, *a: seen.append(fid))
        assert len(seen) == 4


class TestResumeCursor:
    def test_cursor_persisted(self, repos, config, setup):
        """Cancel mitten im Walk → Cursor bleibt auf dem abbrechenden
        Eintrag (Ordner-Cursor ``cursor:dir:X`` oder Datei); ein kompletter
        Lauf setzt ihn zurück."""
        src, job_id = setup
        for i in range(80):
            with open(os.path.join(src.root_path, f"n{i:03d}.png"), "wb") as f:
                f.write(b"x" * 10)
        repos.jobs.request_cancel(job_id)
        walk_source(src, job_id, repos, config)
        job = repos.jobs.get(job_id)
        assert job.cursor_path
        # Ordner-Cursor (Sub-Order wurde betreten) oder Datei-Cursor
        if job.cursor_path.startswith("cursor:dir:"):
            assert os.path.isdir(job.cursor_path[len("cursor:dir:"):])
        else:
            assert os.path.isfile(job.cursor_path)
        # kompletter Lauf → Reset
        repos.jobs.clear_cancel(job_id)
        walk_source(src, job_id, repos, config)
        assert repos.jobs.get(job_id).cursor_path == ""

    def test_resume_from_cursor_finds_rest(self, repos, config, setup):
        src, job_id = setup
        # Cursor künstlich mitten im Baum: a.png verarbeitet
        repos.jobs.set_cursor(job_id, os.path.join(src.root_path, "a.png"))
        res = walk_source(src, job_id, repos, config)
        # Start hinter a.png → b.JPG, sub/c.jpeg, sub/deep/d.mp4
        assert res.found == 3
        assert res.new == 3
        rels = {r.rel_path for r in repos.media.iter_all()}
        assert "a.png" not in rels
        assert "sub/deep/d.mp4" in rels

    def test_cursor_reset_after_full_walk(self, repos, config, setup):
        # Kompletter Lauf setzt den Cursor zurück → der nächste (Resume-)
        # Scan startet wieder bei der Wurzel.
        src, job_id = setup
        walk_source(src, job_id, repos, config)
        assert repos.jobs.get(job_id).cursor_path == ""

    def test_cursor_set_on_cancel(self, repos, config, setup):
        # Cancel mitten im Walk → Cursor bleibt auf dem abbrechenden Eintrag
        # (Ordner-Cursor oder Datei, je nachdem wo der Cancel fiel).
        src, job_id = setup
        for i in range(80):
            with open(os.path.join(src.root_path, f"n{i:03d}.png"), "wb") as f:
                f.write(b"x" * 10)
        repos.jobs.request_cancel(job_id)
        walk_source(src, job_id, repos, config)
        job = repos.jobs.get(job_id)
        assert job.cursor_path
        if job.cursor_path.startswith("cursor:dir:"):
            assert os.path.isdir(job.cursor_path[len("cursor:dir:"):])
        else:
            assert os.path.isfile(job.cursor_path)


class TestCancel:
    def test_cancel_stops_walk(self, repos, config, setup):
        src, job_id = setup
        # 84 Dateien → Cancel-Schwelle (50) wird überschritten; Flag ist
        # vorab gesetzt, der erste Check bricht ab.
        for i in range(80):
            with open(os.path.join(src.root_path, f"n{i:03d}.png"), "wb") as f:
                f.write(b"x" * 10)
        repos.jobs.request_cancel(job_id)
        res = walk_source(src, job_id, repos, config)
        assert res.cancelled is True
        assert res.found < 84     # nicht alles


class TestErrorFile:
    def test_disappearing_file_no_abort(self, repos, config, setup, monkeypatch):
        src, job_id = setup
        target = os.path.join(src.root_path, "b.JPG").lower()
        orig = os.DirEntry.stat

        def flaky_stat(self, follow_symlinks=True, **kw):
            if self.path.lower() == target:
                raise PermissionError("gone")
            return orig(self, follow_symlinks=follow_symlinks, **kw)

        monkeypatch.setattr(os.DirEntry, "stat", flaky_stat)
        res = walk_source(src, job_id, repos, config)
        assert res.errors >= 1
        errs, total = repos.errors.list_paged(0, 10)
        assert total >= 1
        assert errs[0]["stage"] == "enumerate"
        # die übrigen Dateien werden trotzdem erfasst
        assert res.found >= 3


class TestAttachSource:
    def test_attach_idempotent(self, repos, tree):
        s1 = attach_source(repos, "Test", tree)
        s2 = attach_source(repos, "Test", tree)
        assert s1.id == s2.id
        assert len(repos.sources.list_all()) == 1

    def test_attach_stores_volume_identity(self, repos, tree):
        s = attach_source(repos, "Test", tree)
        assert s.id is not None
        # tmp_path liegt auf C: → Serial+Label des Systemvolumes
        assert s.volume_serial or s.volume_label

    def test_volume_rebind(self, repos, tmp_path):
        """Zwei Verzeichnisse auf demselben Volume (identische Serial+Label,
        kein exakter Root-Treffer) → Twin-Neandankung: DIESELBE Quelle wird
        auf den neuen Root umbogen, statt einer zweiten Quelle anzulegen.
        (Echte Volume-Wechsel haben andere Serials → getrennte Quellen.)"""
        os.makedirs(str(tmp_path / "a"))
        os.makedirs(str(tmp_path / "b"))
        src_a = attach_source(repos, "A", str(tmp_path / "a"))
        src_b = attach_source(repos, "B", str(tmp_path / "b"))
        assert src_b.id == src_a.id
        assert len(repos.sources.list_all()) == 1
        # Root wurde auf b/ neagedankt; Quelle bibt ihr Volume-Label bei.
        s = repos.sources.get(src_a.id)
        assert os.path.normcase(s.root_path) == os.path.normcase(str(tmp_path / "b"))