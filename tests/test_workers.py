# -*- coding: utf-8 -*-
"""Worker-Tests (offscreen): ScanWorker mit lauschem Pipeline-Stub
(sys.modules-Monkeypatch; ohne Pipeline → failed), ThumbPool verarbeitet
3 Bilder, AnalysisWorker mit phash/lsh-Stubs."""
from __future__ import annotations

import os
import sys
import types

import pytest
from PIL import Image
from PySide6.QtTest import QSignalSpy

from app.core.models import MediaKind
from app.database.connection import connect
from app.database.repositories import Repositories
from app.workers.analysis_worker import AnalysisWorker
from app.workers.scan_worker import ScanWorker
from app.workers.thumb_worker import ThumbPool

pytestmark = pytest.mark.usefixtures("qapp")


@pytest.fixture()
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def trepos(paths):
    """Repositories auf paths.db_path (data/app.db).

    Der conftest-`con`-Fixture verbindet tmp_path/app.db — die Worker
    öffnen aber paths.db_path. Worker-Tests müssen DIESE Datei bespielen,
    sonst sieht der Worker eine leere (frisch migrierte) DB."""
    c = connect(paths.db_path)
    r = Repositories(c)
    yield r
    c.close()


def _source(repos) -> int:
    """Quelle mit FK-Eintrag anlegen (media_files.source_id FK)."""
    return repos.sources.add("test", "root")


def _commit(repos) -> None:
    """Seeding-Transaktion des Main-Thread-Fixtures committen.

    Der `con`-Fixture-Halter startet bei den ersten Writes (sources/media/
    jobs) eine Write-Transaktion; bleibt sie offen, blockiert sie den
    Worker-Thread bei JEDEM Worker-Write bis zum busy_timeout (zweiter
    WAL-Writer) → "database is locked"."""
    repos.con.commit()


def _jpg(path: str, color=(40, 90, 200)) -> str:
    Image.new("RGB", (320, 240), color).save(path, "JPEG")
    return path


def _media(path: str, fid: int) -> "object":
    from app.core.models import MediaFile
    st = os.stat(path)
    return MediaFile(id=fid, source_id=1, rel_path=os.path.basename(path),
                     full_path=path, kind=MediaKind.IMAGE, size=st.st_size,
                     mtime=st.st_mtime)


def _stub_pipeline(monkeypatch, run_pipeline):
    mod = types.ModuleType("app.duplicates.pipeline")
    mod.run_pipeline = run_pipeline
    monkeypatch.setitem(sys.modules, "app.duplicates.pipeline", mod)


class TestScanWorker:
    def test_finished_summary(self, qapp, paths, config, trepos, monkeypatch):
        job_id = trepos.jobs.create(_source(trepos))
        _commit(trepos)

        def run_pipeline(repos_, config_, job_):
            repos_.media.count()   # Repos tatsächlich benutzt
            return {"files": 42}

        _stub_pipeline(monkeypatch, run_pipeline)
        worker = ScanWorker(paths.db_path, config, job_id)
        spy_done = QSignalSpy(worker.summary)
        spy_fail = QSignalSpy(worker.failed)
        spy_prog = QSignalSpy(worker.progress)
        worker.start()
        assert worker.wait(10000)
        worker.drain_signals()
        qapp.processEvents()
        assert spy_fail.count() == 0, \
            [spy_fail.at(i)[0] for i in range(spy_fail.count())]
        assert spy_done.count() == 1
        summary = spy_done.at(0)[0]
        assert summary["files"] == 42
        assert summary["job_id"] == job_id
        assert spy_prog.count() >= 2      # Start + Ende

    def test_progress_carries_counters(self, qapp, paths, config, trepos,
                                       monkeypatch):
        job_id = trepos.jobs.create(_source(trepos))
        _commit(trepos)
        # Der Stub-Pipeline simuliert Scan-Fortschritt über update_progress —
        # der Worker emittiert den Start- (0,0,0) und den Schluss-Posten.
        _stub_pipeline(monkeypatch,
                       lambda repos_, config_, job_:
                       (repos_.jobs.update_progress(job_, found=11, hashed=5,
                                                    errors=1),
                        {"files": 11})[1])
        worker = ScanWorker(paths.db_path, config, job_id)
        spy = QSignalSpy(worker.progress)
        worker.start()
        assert worker.wait(10000)
        worker.drain_signals()
        qapp.processEvents()
        last = spy.at(spy.count() - 1)   # (job, phase, found, hashed, errors)
        assert last[0] == job_id
        assert last[2] == 11 and last[3] == 5 and last[4] == 1

    def test_pipeline_error_goes_to_failed(self, qapp, paths, config, trepos,
                                           monkeypatch):
        job_id = trepos.jobs.create(_source(trepos))
        _commit(trepos)

        def run_pipeline(repos_, config_, job_):
            raise RuntimeError("kaputt")

        _stub_pipeline(monkeypatch, run_pipeline)
        worker = ScanWorker(paths.db_path, config, job_id)
        spy = QSignalSpy(worker.failed)
        worker.start()
        assert worker.wait(10000)
        worker.drain_signals()
        qapp.processEvents()
        assert spy.count() == 1
        assert "kaputt" in spy.at(0)[0]

    def test_cancel_sets_db_flag_before_pipeline(self, qapp, paths, config,
                                                 trepos, monkeypatch):
        job_id = trepos.jobs.create(_source(trepos))
        _commit(trepos)

        def run_pipeline(repos_, config_, job_):
            row = repos_.con.execute(
                "SELECT cancel_requested FROM scan_jobs WHERE id=?",
                (job_id,)).fetchone()
            assert row["cancel_requested"] == 1
            return {"cancelled": True}

        _stub_pipeline(monkeypatch, run_pipeline)
        worker = ScanWorker(paths.db_path, config, job_id)
        worker.cancel(job_id)
        assert worker.cancel_requested
        spy = QSignalSpy(worker.summary)
        worker.start()
        assert worker.wait(10000)
        worker.drain_signals()
        qapp.processEvents()
        assert spy.count() == 1


class TestThumbPool:
    def test_three_images(self, qapp, paths, config, tmp_path):
        made = [_media(_jpg(str(tmp_path / f"t{i}.jpg"), (30 * i, 200, 90)),
                       fid=i + 1) for i in range(3)]
        pool = ThumbPool(paths, config, max_threads=2)
        spy = QSignalSpy(pool.thumb_ready)
        for m in made:
            pool.submit(m)
        assert pool.wait(15000)
        pool.drain_signals()
        qapp.processEvents()
        assert spy.count() == 3
        got = sorted((fid, path) for fid, path in pool.results)
        assert [g[0] for g in got] == [1, 2, 3]
        for _, thumb_path in got:
            assert os.path.isfile(thumb_path)
            assert thumb_path.startswith(paths.thumb_dir)
            with Image.open(thumb_path) as im:
                assert max(im.size) == 256


class TestAnalysisWorker:
    def _stubs(self, monkeypatch, groups=None):
        phash_mod = types.ModuleType("app.duplicates.phash")

        def compute_for_file(file, config=None, repos_=None):
            # Vertrag (Review F-2): der PROVIDER persistiert Phash + Bänder —
            # der Worker schreibt nicht mehr nach. Der Stub ahmt das nach.
            seed = abs(hash(os.path.basename(file.full_path))) & 0xFFFFFFFFFFFFFFFF
            d, p = seed, seed >> 1
            if repos_ is not None:
                repos_.phash.set(file.id, d, p)
                repos_.lsh.replace_bands(file.id, p)
            return (d, p)

        phash_mod.compute_for_file = compute_for_file
        lsh_mod = types.ModuleType("app.duplicates.lsh")

        def group_candidates(repos_, config_=None):
            return list(groups or [])

        lsh_mod.group_candidates = group_candidates
        monkeypatch.setitem(sys.modules, "app.duplicates.phash", phash_mod)
        monkeypatch.setitem(sys.modules, "app.duplicates.lsh", lsh_mod)

    def test_hashes_and_groups(self, qapp, paths, config, trepos, monkeypatch):
        src_id = _source(trepos)
        ids = []
        for i in range(3):
            p = _jpg(os.path.join(paths.root, f"img{i}.jpg"),
                     (i * 60, 100, 100))
            fid, _, _ = trepos.media.upsert(src_id, f"img{i}.jpg", p,
                                            MediaKind.IMAGE,
                                            os.path.getsize(p),
                                            os.path.getmtime(p))
            ids.append(fid)
        _commit(trepos)
        self._stubs(monkeypatch,
                    groups=[{"category": "B", "fingerprint": "abc",
                             "member_ids": ids[:2],
                             "original_file_id": ids[0]}])
        worker = AnalysisWorker(paths.db_path, config)
        spy_sum = QSignalSpy(worker.summary)
        spy_prog = QSignalSpy(worker.progress)
        spy_fail_dbg = QSignalSpy(worker.failed)
        worker.start()
        assert worker.wait(10000)
        worker.drain_signals()
        qapp.processEvents()
        assert spy_sum.count() == 1, \
            (spy_sum.count(), [spy_fail_dbg.at(i)[0]
                               for i in range(spy_fail_dbg.count())])
        summary = spy_sum.at(0)[0]
        assert summary["hashed"] == 3
        assert summary["errors"] == 0
        assert summary["groups"] == 1
        assert summary["total"] == 3
        # DB: pHash + LSH-Bänder + Gruppe angelegt
        for fid in ids:
            row = trepos.phash.get(fid)
            assert row is not None
        rows, total = trepos.groups.list_paged(0, 10)
        assert total == 1
        gid = rows[0]["id"]
        assert sorted(trepos.groups.file_ids(gid)) == sorted(ids[:2])
        assert spy_prog.count() >= 4   # phash-Fortschritt je Datei + done

    def test_missing_modules_fail_clean(self, qapp, paths, config, trepos,
                                        monkeypatch):
        """phash/lsh fehlen im sys.modules → ImportError → failed-Signal.

        Ein sys.modules-Eintrag = None lässt den Import-Mechanismus mit
        ImportError abbrechen ("import halted") — funktioniert auch, wenn
        Agent 1 die echten Module längst auf der Platte hat."""
        src_id = _source(trepos)
        p = _jpg(os.path.join(paths.root, "solo.jpg"))
        trepos.media.upsert(src_id, "solo.jpg", p, MediaKind.IMAGE,
                            os.path.getsize(p), os.path.getmtime(p))
        _commit(trepos)
        for name in ("app.duplicates.phash", "app.duplicates.lsh"):
            monkeypatch.setitem(sys.modules, name, None)
        worker = AnalysisWorker(paths.db_path, config)
        spy = QSignalSpy(worker.failed)
        worker.start()
        assert worker.wait(10000)
        worker.drain_signals()
        qapp.processEvents()
        assert spy.count() == 1
        assert "phash" in spy.at(0)[0]