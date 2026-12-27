# -*- coding: utf-8 -*-
"""Scans-Seite: Job-Liste (gepaggt), Start/Abbrechen, Live-Progress."""
from __future__ import annotations

import os
import sqlite3

from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QGroupBox, QHBoxLayout, QLineEdit, QProgressBar,
    QMessageBox, QPushButton, QLabel, QSpinBox, QVBoxLayout, QWidget,
)

from app.database.connection import backup_database
from app.gui.security_dialog import SecurityDialog
from app.gui.defect_dialog import DefectDialog
from app.security import defects
from app.gui.app_context import AppContext
from app.gui.widgets.paged_table import PagedTable
from app.scanner.options import ScanOptions
from app.core.volumes import volume_info
from app.core.i18n import tr
from app.gui.widgets.tag_sources import offer_tag


PHASES = {
    "enumerate": "Dateien erfassen",
    "partial": "Schnellvergleich gleich großer Dateien",
    "full": "Inhalte vollständig vergleichen",
    "phash": "Bilder analysieren",
    "group": "Ähnliche Bilder gruppieren",
    "video": "Videos vergleichen",
}


class ScansPage(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._folder_only = False
        self._scanned_source = None
        self.worker = None  # ScanWorker (lazy, von main_window gesetzt)
        lay = QVBoxLayout(self)

        # Start
        top = QHBoxLayout()
        self.cmb_source = QComboBox()
        self.cmb_source.addItem(tr("Alle Quellen"), None)
        top.addWidget(QLabel(tr("Quelle:")))
        top.addWidget(self.cmb_source)
        self.btn_start = QPushButton(tr("Scan starten"))
        self.btn_start.setObjectName("Primary")
        top.addWidget(self.btn_start)
        self.btn_cancel = QPushButton(tr("Abbrechen"))
        self.btn_cancel.setEnabled(False)
        top.addWidget(self.btn_cancel)
        top.addStretch(1)
        lay.addLayout(top)

        # Batch limits
        limits = QHBoxLayout()
        self.cmb_kind = QComboBox()
        for label, value in ((tr("Bilder und Videos"), ""), (tr("Nur Bilder"), "image"),
                             (tr("Nur Videos"), "video")):
            self.cmb_kind.addItem(label, value)
        self.spn_limit = QSpinBox()
        self.spn_limit.setRange(0, 1_000_000)
        self.spn_limit.setSingleStep(1000)
        self.spn_limit.setSpecialValueText(tr("alle"))
        self.spn_limit.setToolTip(tr("Höchstens so viele neue Dateien je Lauf. "
                                  "Der nächste Lauf macht dort weiter."))
        self.edt_folder = QLineEdit()
        self.edt_folder.setReadOnly(True)
        self.edt_folder.setPlaceholderText(tr("ganze Quelle"))
        btn_folder = QPushButton(tr("Ordner wählen …"))
        btn_folder.clicked.connect(self._pick_folder)
        btn_clear = QPushButton(tr("Ordner leeren"))
        btn_clear.clicked.connect(self.edt_folder.clear)
        for label, widget in ((tr("Inhalt:"), self.cmb_kind),
                              (tr("Neue Dateien je Lauf:"), self.spn_limit),
                              (tr("Nur Ordner:"), self.edt_folder)):
            limits.addWidget(QLabel(label))
            limits.addWidget(widget, 1 if widget is self.edt_folder else 0)
        limits.addWidget(btn_folder)
        limits.addWidget(btn_clear)
        lay.addLayout(limits)

        # Progress
        box = QGroupBox(tr("Laufender Scan"))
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
             (tr("Quelle"), lambda r: tr("alle") if r[1] is None else str(r[1]), 70),
             ("Status", lambda r: r[2], 90),
             ("Phase", lambda r: r[3], 90),
             (tr("Gefunden"), lambda r: f"{r[4]:,}".replace(",", "."), 90),
             (tr("Gehasht"), lambda r: f"{r[5]:,}".replace(",", "."), 90),
             (tr("Fehler"), lambda r: str(r[6]), 70),
             (tr("Gestartet"), lambda r: r[7] or "", 140),
             (tr("Defekt"), lambda r: str(r[8]) if r[8] else "", 70)],
            page_size=50)
        lay.addWidget(self.table)

        manage = QHBoxLayout()
        self.btn_delete = QPushButton(tr("Ausgewählten Scan löschen …"))
        self.btn_delete.clicked.connect(self._delete_scan)
        self.btn_reset = QPushButton(tr("Alles zurücksetzen …"))
        self.btn_reset.clicked.connect(self._reset_all)
        manage.addWidget(self.btn_delete)
        manage.addWidget(self.btn_reset)
        self.btn_security = QPushButton(tr("Sicherheitsprüfung …"))
        self.btn_security.clicked.connect(self._security_check)
        manage.addWidget(self.btn_security)
        self.table.model.row_color = lambda r: (defects.RED, defects.ON_RED) if r[8] else None
        self.btn_defects = QPushButton(tr("Defekte Dateien …"))
        self.btn_defects.clicked.connect(self._defect_files)
        manage.addWidget(self.btn_defects)
        manage.addStretch(1)
        lay.addLayout(manage)

        self.btn_start.clicked.connect(self._start)
        self.btn_cancel.clicked.connect(self._cancel)

    # ------------------------------------------------------------------ Daten
    def _fetch(self, offset: int, limit: int):
        jobs = self.ctx.repos.jobs.list_recent(500)
        total = len(jobs)
        broken = defects.per_scan(self.ctx.repos)
        rows = [(j.id, j.source_id, j.status.value, j.phase.value,
                 j.files_found, j.files_hashed, j.files_error,
                 j.started_at, broken.get(j.id, 0)) for j in jobs[offset:offset + limit]]
        return rows, total

    def refresh(self) -> None:
        cur = self.cmb_source.currentData()
        self.cmb_source.clear()
        self.cmb_source.addItem(tr("Alle Quellen"), None)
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
        folder = self.edt_folder.text()
        if folder:
            source_id = self._source_for(folder)
        self._folder_only = bool(folder)
        self._scanned_source = source_id
        options = ScanOptions(kind=self.cmb_kind.currentData(),
                              limit=self.spn_limit.value(), folder=folder)
        job_id = self.ctx.repos.jobs.create(source_id)
        # Contract: ScanWorker(db_path, config, job_id) — AppContext liefert
        # paths.db_path + config (Security S-1).
        self.worker = ScanWorker(self.ctx.paths.db_path, self.ctx.config,
                                 job_id, options=options)
        self.worker.step.connect(self._on_step)
        # summary(dict) statt QThread.finished (liefert Exit-Code) (S-2).
        self.worker.summary.connect(self._on_finished)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()
        self.btn_start.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        self.bar.setRange(0, 0)
        self.lbl_phase.setText(tr('Job #{} läuft …').format(job_id))

    def _backup(self) -> str | None:
        try:
            return backup_database(
                self.ctx.con, os.path.join(self.ctx.paths.data_dir, "backup"))
        except (OSError, sqlite3.Error) as error:
            QMessageBox.warning(self, tr("Zurücksetzen"), tr(
                "Sicherung fehlgeschlagen, nichts geändert:\n{}").format(error))
            return None

    def _busy(self) -> bool:
        if self.worker is not None and self.worker.isRunning():
            QMessageBox.information(self, "Scan",
                                    tr("Bitte erst den laufenden Scan beenden."))
            return True
        return False

    def _delete_scan(self) -> None:
        row = self.table.selected_row()
        if row is None:
            QMessageBox.information(self, "Scan", tr("Bitte zuerst einen Scan auswählen."))
            return
        if self._busy():
            return
        job_id = row[0]
        box = QMessageBox(QMessageBox.Warning, tr("Scan löschen"), tr(
            "Scan #{} löschen?\n\nNur Protokoll: die gefundenen Dateien bleiben in "
            "den Ansichten.\nMit Ergebnissen: Dateiliste, Hashes, Gruppen und "
            "Markierungen dieses Scans werden aus der Datenbank entfernt.\n\n"
            "Deine Dateien bleiben unangetastet. Vorher wird gesichert.").format(job_id),
            parent=self)
        log_only = box.addButton(tr("Nur Protokoll"), QMessageBox.AcceptRole)
        with_results = box.addButton(tr("Mit Ergebnissen"), QMessageBox.DestructiveRole)
        cancel = box.addButton(tr("Abbrechen"), QMessageBox.RejectRole)
        box.setDefaultButton(cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked not in (log_only, with_results) or self._backup() is None:
            return
        self.ctx.repos.jobs.delete(job_id, results=clicked is with_results)
        self.table.reload()

    def _reset_all(self) -> None:
        if self._busy():
            return
        if QMessageBox.question(self, tr("Alles zurücksetzen …"), tr(
                "Alle Scans und Ergebnisse aus der Datenbank entfernen? Quellen, "
                "Verlauf und deine Dateien bleiben. Vorher wird gesichert.")
                ) != QMessageBox.Yes:
            return
        backup = self._backup()
        if backup is None:
            return
        self.ctx.repos.sources.reset_results(None)
        for job in self.ctx.repos.jobs.list_recent(100000):
            self.ctx.repos.jobs.delete(job.id)
        self.table.reload()
        QMessageBox.information(self, tr("Zurücksetzen"),
                                tr("Erledigt. Sicherung: {}").format(backup))

    def _security_check(self) -> None:
        if self._busy():
            return
        SecurityDialog(self.ctx, self).exec()
        self.table.reload()

    def _defect_files(self) -> None:
        if self._busy():
            return
        DefectDialog(self.ctx, self).exec()
        self.table.reload()

    def _pick_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, tr("Ordner scannen"),
                                                  self.edt_folder.text())
        if folder:
            self.edt_folder.setText(os.path.normpath(folder))

    def _source_for(self, folder: str) -> int:
        """Source that contains the folder; the folder becomes one if none."""
        target = os.path.normcase(os.path.normpath(folder))
        for source in self.ctx.repos.sources.list_active():
            root = os.path.normcase(os.path.normpath(source.root_path))
            if target == root or target.startswith(root.rstrip(os.sep) + os.sep):
                return source.id
        label = os.path.basename(folder) or folder
        # not attach_source(): it treats a second folder on the same drive as
        # the old source under a new path
        volume = volume_info(folder)
        return self.ctx.repos.sources.add(
            label, os.path.normpath(folder),
            volume_serial=volume.serial if volume else 0,
            volume_label=volume.label if volume else "")

    def _cancel(self) -> None:
        if self.worker is not None:
            self.worker.cancel()
            self.lbl_phase.setText(tr("Cancel angefordert …"))

    def _on_step(self, phase: str, done: int, total: int) -> None:
        name = tr(PHASES.get(phase, phase))
        self.bar.setRange(0, total)          # 0 = busy indicator
        self.bar.setValue(done if total else 0)
        count = f"{done:,} / {total:,}" if total else f"{done:,}"
        self.lbl_phase.setText(f"{name}: {count}".replace(",", "."))

    def _finish(self, text: str) -> None:
        self.btn_start.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        self.bar.setRange(0, 100)
        self.lbl_phase.setText(text)
        self.table.reload()

    def _on_finished(self, summary: dict) -> None:
        new_groups = sum(summary.get(k, 0) for k in
                         ("a_groups", "b_groups", "c_groups", "d_groups",
                          "e_groups"))
        cancelled = bool(summary.get("cancelled"))
        self._finish(tr('{}: {} gefunden, {} neue Gruppen').format(tr('Abgebrochen') if cancelled else tr('Fertig'), summary.get('found', '?'), new_groups) + (
                         tr(' · {} Dateien noch offen, für die nächste Portion erneut „Scan starten“').format(summary['remaining'])
                         if summary.get("remaining") else ""))
        self.bar.setValue(0 if cancelled else 100)
        if not cancelled and not summary.get("remaining") and not self._folder_only:
            self._offer_tag()

    def _offer_tag(self) -> None:
        sources = [s for s in self.ctx.repos.sources.list_active()
                   if self._scanned_source in (None, s.id)]
        offer_tag(self, self.ctx, sources)

    def _on_failed(self, message: str) -> None:
        self._finish(tr('Fehler: {}').format(message))
        self.bar.setValue(0)

    def shutdown(self) -> None:
        """Stop a running scan before the window closes."""
        if self.worker is not None and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(30000)
