# -*- coding: utf-8 -*-
"""Scans-Seite: Job-Liste (gepaggt), Start/Abbrechen, Live-Progress."""
from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QComboBox, QGroupBox, QHBoxLayout, QProgressBar, QPushButton, QLabel,
    QVBoxLayout, QWidget,
)

from app.gui.app_context import AppContext
from app.gui.widgets.paged_table import PagedTable


class ScansPage(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.worker = None  # ScanWorker (lazy, von main_window gesetzt)
        # Drain-Timer: der Worker sammelt Signale aus dem Worker-Thread in
        # _pending (direct-connect) — der Main-Thread emittiert sie periodisch
        # erneut, sonst friert der Live-Progress auf 0 (Security S-3).
        self._drain_timer = QTimer(self)
        self._drain_timer.setInterval(250)
        self._drain_timer.timeout.connect(self._drain)
        lay = QVBoxLayout(self)

        # Start
        top = QHBoxLayout()
        self.cmb_source = QComboBox()
        self.cmb_source.addItem("Alle Quellen", None)
        top.addWidget(QLabel("Quelle:"))
        top.addWidget(self.cmb_source)
        self.btn_start = QPushButton("Scan starten")
        self.btn_start.setObjectName("Primary")
        top.addWidget(self.btn_start)
        self.btn_cancel = QPushButton("Abbrechen")
        self.btn_cancel.setEnabled(False)
        top.addWidget(self.btn_cancel)
        top.addStretch(1)
        lay.addLayout(top)

        # Progress
        box = QGroupBox("Laufender Scan")
        bl = QVBoxLayout(box)
        self.bar = QProgressBar()
        self.bar.setFormat("%p % — %v / %m")
        self.lbl_phase = QLabel("—")
        bl.addWidget(self.bar)
        bl.addWidget(self.lbl_phase)
        lay.addWidget(box)

        # Job-Tabelle
        self.table = PagedTable(
            self._fetch,
            [("ID", lambda r: str(r[0]), 50),
             ("Quelle", lambda r: "alle" if r[1] is None else str(r[1]), 70),
             ("Status", lambda r: r[2], 90),
             ("Phase", lambda r: r[3], 90),
             ("Gefunden", lambda r: f"{r[4]:,}".replace(",", "."), 90),
             ("Gehasht", lambda r: f"{r[5]:,}".replace(",", "."), 90),
             ("Fehler", lambda r: str(r[6]), 70),
             ("Gestartet", lambda r: r[7] or "", 140)],
            page_size=50)
        lay.addWidget(self.table)

        self.btn_start.clicked.connect(self._start)
        self.btn_cancel.clicked.connect(self._cancel)

    # ------------------------------------------------------------------ Daten
    def _fetch(self, offset: int, limit: int):
        jobs = self.ctx.repos.jobs.list_recent(500)
        total = len(jobs)
        rows = [(j.id, j.source_id, j.status.value, j.phase.value,
                 j.files_found, j.files_hashed, j.files_error,
                 j.started_at) for j in jobs[offset:offset + limit]]
        return rows, total

    def refresh(self) -> None:
        cur = self.cmb_source.currentData()
        self.cmb_source.clear()
        self.cmb_source.addItem("Alle Quellen", None)
        for s in self.ctx.repos.sources.list_active():
            self.cmb_source.addItem(f"#{s.id} {s.label}", s.id)
        if cur is not None:
            idx = self.cmb_source.findData(cur)
            if idx >= 0:
                self.cmb_source.setCurrentIndex(idx)
        self.table.reload()

    # ------------------------------------------------------------------ Aktionen
    def start_scan(self, source_id: int | None = None) -> None:
        """Vom Dashboard/Quellen-seite aufrufbar."""
        if source_id is not None:
            idx = self.cmb_source.findData(source_id)
            if idx >= 0:
                self.cmb_source.setCurrentIndex(idx)
        self._start()

    def _start(self) -> None:
        from app.workers.scan_worker import ScanWorker  # lazy
        source_id = self.cmb_source.currentData()
        job_id = self.ctx.repos.jobs.create(source_id)
        # Contract: ScanWorker(db_path, config, job_id) — AppContext liefert
        # paths.db_path + config (Security S-1).
        self.worker = ScanWorker(self.ctx.paths.db_path, self.ctx.config,
                                 job_id)
        self.worker.progress.connect(self._on_progress)
        # summary(dict) statt QThread.finished (liefert Exit-Code) (S-2).
        self.worker.summary.connect(self._on_finished)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()
        self._drain_timer.start()
        self.btn_cancel.setEnabled(True)
        self.bar.setValue(0)
        self.lbl_phase.setText(f"Job #{job_id} läuft …")

    def _drain(self) -> None:
        """Gesammelte Worker-Signale im Main-Thread emittieren (S-3)."""
        if self.worker is not None:
            self.worker.drain_signals()

    def _cancel(self) -> None:
        if self.worker is not None:
            self.worker.cancel()
            self.lbl_phase.setText("Cancel angefordert …")

    def _on_progress(self, job_id: int, phase: str, found: int,
                     hashed: int, errors: int) -> None:
        total = max(self.ctx.repos.media.count(), 1)
        self.bar.setMaximum(total)
        self.bar.setValue(found)
        self.lbl_phase.setText(f"Phase {phase} · gefunden {found} · "
                               f"gehasht {hashed} · Fehler {errors}")

    def _on_finished(self, summary: dict) -> None:
        self._drain_timer.stop()
        self.btn_cancel.setEnabled(False)
        new_groups = sum(summary.get(k, 0) for k in
                         ("a_groups", "b_groups", "c_groups", "d_groups"))
        self.lbl_phase.setText(
            f"Fertig: {summary.get('found', '?')} gefunden, "
            f"{new_groups} neue Gruppen"
            + (" · abgebrochen" if summary.get("cancelled") else ""))
        self.table.reload()

    def _on_failed(self, message: str) -> None:
        self._drain_timer.stop()
        self.btn_cancel.setEnabled(False)
        self.lbl_phase.setText(f"Fehler: {message}")
        self.table.reload()