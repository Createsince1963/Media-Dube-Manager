# -*- coding: utf-8 -*-
"""Worker-Tests (offscreen): ScanWorker mit lauschem Pipeline-Stub
(sys.modules-Monkeypatch; ohne Pipeline → failed), ThumbPool verarbeitet
3 Bilder, AnalysisWorker."""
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
    def _seed(self, trepos, tmp_path, count: int) -> None:
        src = _source(trepos)
        for i in range(count):
            p = _jpg(str(tmp_path / f"a{i}.jpg"))
            trepos.media.upsert(src, f"a{i}.jpg", p, MediaKind.IMAGE,
                                os.path.getsize(p), 0.0)
        _commit(trepos)

    def test_one_group_per_motif(self, paths, config, trepos, tmp_path):
        self._seed(trepos, tmp_path, 3)
        worker = AnalysisWorker(paths.db_path, config)
        spy = QSignalSpy(worker.summary)
        worker.start()
        assert worker.wait(20000)
        worker.drain_signals()
        assert spy.count() >= 1
        summary = spy.at(0)[0]
        assert summary["hashed"] == 3
        assert summary["groups"] == 1
        assert trepos.groups.count() == 1

    def test_cancel(self, paths, config, trepos, tmp_path):
        self._seed(trepos, tmp_path, 3)
        worker = AnalysisWorker(paths.db_path, config)
        spy = QSignalSpy(worker.summary)
        worker.cancel()
        worker.start()
        assert worker.wait(20000)
        worker.drain_signals()
        assert spy.at(0)[0]["cancelled"]
        assert trepos.groups.count() == 0
