# -*- coding: utf-8 -*-
"""Cancel mitten im Walk → Resume setzt fort, keine Doppel."""
from __future__ import annotations

import os

import pytest

from app.core.models import ScanStatus
from app.scanner.walker import walk_source
from app.scanner.walker import attach_source


@pytest.fixture()
def big_tree(tmp_path):
    """600+ Dateien in 3 Unterordnern (Batch-500 + Cursor-Schwellen)."""
    root = tmp_path / "src"
    for d in ("a", "b", "c"):
        (root / d).mkdir(parents=True)
    for i in range(650):
        sub = "abc"[i % 3]
        p = root / sub / f"f{i:04d}.png"
        p.write_bytes(bytes([i % 251]))
    return str(root)


class TestCancelResume:
    def test_cancel_midwalk_then_resume(self, repos, config, big_tree):
        src = attach_source(repos, "S", big_tree)
        job_id = repos.jobs.create(src.id)

        # --- Lauf 1: Cancel nach dem ersten Batch (500) triggerbar machen.
        # Cancel-Flag wird über den Progress-Callback gesetzt, sobald 300
        # Dateien gefunden wurden.
        state = {"cancelled": False}

        def cancel_late(fid, found, new, changed, errors):
            if not state["cancelled"] and found >= 300:
                repos.jobs.request_cancel(job_id)
                state["cancelled"] = True

        res1 = walk_source(src, job_id, repos, config,
                           on_progress=cancel_late)
        assert res1.cancelled is True
        first_run = res1.found
        assert 0 < first_run < 650
        job = repos.jobs.get(job_id)
        assert job.cursor_path

        # --- Lauf 2: Resume ohne Cursor-Reset (Cancel-Flag löschen,
        # der Walker prüft nicht selbst, ob er fortsetzt).
        repos.con.execute(
            "UPDATE scan_jobs SET cancel_requested=0 WHERE id=?", (job_id,))
        repos.con.commit()
        res2 = walk_source(src, job_id, repos, config)
        assert res2.cancelled is False
        # Resume-Semantik: Der Cancel feuert beim Batch-500-Flush; der
        # Cursor steht dann auf der 183. Datei in b (f0547). Lauf 2
        # beginnt im Eltern-Ordner: b hinter f0547 (217−183 = 34 Einträge,
        # alle schon in DB → new=0) + c/ vollständig (216: 66 re-found +
        # 150 neu).
        assert res2.found == 34 + 216
        assert res2.new == 150

        # --- Keine Doppel: Unique-Index hält, resume findet nur Rest.
        assert repos.media.count() == 650
        # zweiter kompletter Lauf: alles bekannt, nichts neu
        repos.jobs.set_cursor(job_id, "")
        res3 = walk_source(src, job_id, repos, config)
        assert res3.found == 650
        assert res3.new == 0

    def test_resume_after_cursor_set_manually(self, repos, config, big_tree):
        src = attach_source(repos, "S", big_tree)
        job_id = repos.jobs.create(src.id)
        mid = os.path.join(big_tree, "a", "f0300.png")
        repos.jobs.set_cursor(job_id, mid)
        res = walk_source(src, job_id, repos, config)
        # a/ enthält nur die Dateien mit i%3==0 (217 Stück); a/f0300 ist
        # a's 101. Datei → hinter dem Cursor liegen 116 (a) + 217 (b) +
        # 216 (c) = 549.
        assert res.found == 549
        assert res.new == 549