"""Dialog for the optional, read-only safety checks."""
from __future__ import annotations

import csv
import threading

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QProgressBar,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from app.core.i18n import tr
from app.gui.app_context import AppContext
from app.gui.widgets.scan_selector import ScanSelector
from app.organize import scans
from app.security import checks, defects

MAX_ROWS = 5000


class _Worker(QThread):
    progress = Signal(int, int)
    done = Signal(object)

    def __init__(self, files, enabled, ffprobe, parent=None):
        super().__init__(parent)
        self.args = (files, enabled, ffprobe)
        self.stop = threading.Event()

    def run(self):
        try:
            result = checks.run(*self.args, on_progress=self.progress.emit,
                                cancelled=self.stop.is_set)
        except Exception as exc:  # noqa: BLE001 - shown in the table
            result = [checks.Finding("content", checks.WARNING, "", str(exc))]
        self.done.emit(result)


class SecurityDialog(QDialog):
    def __init__(self, ctx: AppContext, parent=None, only: str = "") -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.only = only          # run just this check, stored choice stays
        self.checked_files: list[tuple[str, str]] = []
        self.worker: _Worker | None = None
        self.findings: list[checks.Finding] = []
        self.setWindowTitle(tr("Sicherheitsprüfung"))
        self.resize(1000, 620)

        lay = QVBoxLayout(self)
        intro = QLabel(tr("Liest nur: keine Datei wird verändert, verschoben oder gelöscht. "
                          "Die Ergebnisse sind Hinweise, kein Beweis für Unbedenklichkeit."))
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.selector = ScanSelector(ctx)
        lay.addWidget(self.selector)

        texts = {
            "content": tr("Inhalt passt nicht zur Endung (z. B. Programm als .jpg)"),
            "oversize": tr("Übergröße (sehr große Bilder)"),
            "damaged": tr("Defekte oder abgeschnittene Dateien (liest alles, dauert länger)"),
            "defender": tr("Windows Defender über die Ordner laufen lassen (meldet nur)"),
        }
        stored = checks.enabled_checks(ctx.config.get("security"))
        self.boxes = {}
        for name in checks.CHECKS:
            box = QCheckBox(texts[name])
            box.setChecked(stored[name] if not only else name == only)
            box.setVisible(not only)
            box.toggled.connect(self._store)
            lay.addWidget(box)
            self.boxes[name] = box

        row = QHBoxLayout()
        self.btn_start = QPushButton(tr("Prüfung starten"))
        self.btn_start.setObjectName("Primary")
        self.btn_cancel = QPushButton(tr("Abbrechen"))
        self.btn_cancel.setEnabled(False)
        self.btn_save = QPushButton(tr("Bericht speichern …"))
        self.btn_save.setEnabled(False)
        for button in (self.btn_start, self.btn_cancel, self.btn_save):
            row.addWidget(button)
        row.addStretch(1)
        lay.addLayout(row)

        self.bar = QProgressBar()
        self.bar.setVisible(False)
        lay.addWidget(self.bar)
        self.status = QLabel()
        lay.addWidget(self.status)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(
            [tr("Stufe"), tr("Prüfung"), tr("Hinweis"), tr("Datei / Ordner")])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.setColumnWidth(2, 340)
        lay.addWidget(self.table, 1)

        self.btn_start.clicked.connect(self.start)
        self.btn_cancel.clicked.connect(self.cancel)
        self.btn_save.clicked.connect(self._save)

    def enabled(self) -> dict[str, bool]:
        return {name: box.isChecked() for name, box in self.boxes.items()}

    def _store(self, _checked=False) -> None:
        if self.only:
            return
        self.ctx.config.set("security", self.enabled())
        self.ctx.save_config()

    def files(self) -> list[tuple[str, str]]:
        repos = self.ctx.repos
        ids = scans.effective_ids(scans.list_scans(repos), self.ctx.scan_choice)
        clause, args = scans.scan_clause(ids)
        return [(row[0], row[1]) for row in repos.media.con.execute(
            f"SELECT full_path, kind FROM media_files WHERE status='present' AND {clause}"
            " ORDER BY full_path", args)]

    def start(self) -> None:
        enabled = self.enabled()
        if not any(enabled.values()):
            self.status.setText(tr("Bitte mindestens eine Prüfung aktivieren."))
            return
        files = self.files()
        if not files:
            self.status.setText(tr("Keine Dateien zu prüfen."))
            return
        config = self.ctx.config
        self.checked_files = files
        self.table.setRowCount(0)
        self.worker = _Worker(files, enabled, config.ffprobe_exe if config.ffmpeg_ok else "", self)
        self.worker.progress.connect(self._on_progress)
        self.worker.done.connect(self._on_done)
        self._busy(True)
        self.status.setText(tr("Prüfe {} Dateien …").format(len(files)))
        self.worker.start()

    def cancel(self) -> None:
        if self.worker:
            self.worker.stop.set()

    def _busy(self, busy: bool) -> None:
        self.btn_start.setEnabled(not busy)
        self.btn_cancel.setEnabled(busy)
        self.selector.setEnabled(not busy)
        for box in self.boxes.values():
            box.setEnabled(not busy)
        self.bar.setVisible(busy)
        if busy:
            self.btn_save.setEnabled(False)
            self.bar.setRange(0, 0)

    def _on_progress(self, done: int, total: int) -> None:
        self.bar.setRange(0, total)          # total 0: busy indicator (Defender)
        self.bar.setValue(done)
        if not total:
            self.status.setText(tr("Windows Defender prüft …"))

    def _on_done(self, findings: list) -> None:
        stopped = self.worker is not None and self.worker.stop.is_set()
        order = {checks.DANGER: 0, checks.WARNING: 1, checks.INFO: 2}
        self.findings = sorted(findings, key=lambda f: order[f.level])
        self._busy(False)
        enabled = self.enabled()
        if enabled["damaged"] and not stopped:
            defects.update(self.ctx.repos, self.checked_files, findings, self.ctx.config.ffmpeg_ok)
        self.table.setRowCount(min(len(self.findings), MAX_ROWS))
        for row, finding in enumerate(self.findings[:MAX_ROWS]):
            for column, text in enumerate(self._row(finding)):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                if finding.check == "damaged" and finding.path:
                    item.setBackground(QColor(defects.RED))
                    item.setForeground(QColor(defects.ON_RED))
                self.table.setItem(row, column, item)
        self.btn_save.setEnabled(bool(self.findings))
        warnings = sum(1 for f in self.findings if f.level != checks.INFO)
        text = tr("Abgebrochen.") if stopped else tr("Fertig.")
        self.status.setText(text + " " + tr("{} Warnungen, {} Einträge.").format(
            warnings, len(self.findings)))

    @staticmethod
    def _row(finding: checks.Finding) -> tuple[str, str, str, str]:
        levels = {checks.DANGER: tr("Gefahr"), checks.WARNING: tr("Warnung"), checks.INFO: tr("Info")}
        names = {"content": tr("Inhalt"), "oversize": tr("Übergröße"),
                 "damaged": tr("Defekt"), "defender": "Defender"}
        return levels[finding.level], names[finding.check], finding.message, finding.path

    def _save(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Bericht speichern …"), "security_report.csv", "CSV (*.csv)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle, delimiter=";")
            writer.writerows(self._row(f) for f in self.findings)
        self.status.setText(path)

    def done(self, result: int) -> None:      # close, Esc and the window button
        if self.worker and self.worker.isRunning():
            self.worker.stop.set()
            self.worker.wait()
        super().done(result)
