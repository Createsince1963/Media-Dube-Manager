# -*- coding: utf-8 -*-
"""Dialog: sort files into a target folder with date sub folders and names."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QProgressDialog,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from app.core import dates
from app.gui.app_context import AppContext
from app.gui.widgets.transfer_progress import TransferProgress
from app.organize import mover, naming, planner, scans
from app.core.i18n import tr

SAMPLE_ROWS = 10          # examples shown in the table
SAMPLE_SCAN = 50          # files read to find them
CONFIRM_ROWS = 3          # examples repeated in the confirm dialog


class OrganizeDialog(QDialog):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.operations: list[planner.Operation] = []
        self.setWindowTitle(tr("In Zielordner einsortieren"))
        self.resize(1300, 800)
        setting = ctx.repos.settings.get

        lay = QVBoxLayout(self)
        form = QFormLayout()
        lay.addLayout(form)

        self.scans = scans.list_scans(ctx.repos)
        chosen = scans.effective_ids(self.scans, ctx.scan_choice)
        self.lst_scans = QListWidget()
        self.lst_scans.setMaximumHeight(96)
        for index, scan in enumerate(self.scans):
            item = QListWidgetItem(scans.scan_text(scan, index == 0))
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            item.setCheckState(
                Qt.Checked if scan.job_id in chosen else Qt.Unchecked)
            self.lst_scans.addItem(item)
        form.addRow("Scans:", self.lst_scans)

        row = QHBoxLayout()
        self.ed_target = QLineEdit(setting("organize_target", ""))
        self.ed_target.setPlaceholderText(tr("Zielverzeichnis wählen …"))
        pick = QPushButton(tr("Wählen …"))
        pick.clicked.connect(self._pick)
        row.addWidget(self.ed_target, 1)
        row.addWidget(pick)
        form.addRow(tr("Zielverzeichnis:"), row)

        self.cmb_folder = self._preset_box(
            naming.FOLDER_PRESETS,
            setting("organize_folder", naming.FOLDER_PRESETS[0][1]))
        form.addRow(tr("Unterordner:"), self.cmb_folder)
        self.cmb_name = self._preset_box(
            naming.NAME_PRESETS,
            setting("organize_name", naming.NAME_PRESETS[0][1]))
        form.addRow(tr("Dateiname:"), self.cmb_name)
        hint = QLabel(tr("Platzhalter: [Y] Jahr, [M] Monat, [D] Tag, [h] Stunde, "
                      "[m] Minute, [s] Sekunde, [name] Originalname. "
                      "Anderer Text bleibt stehen, die Dateiendung bleibt. "
                      "Unterordner [Quellstruktur] behält die Ordner der "
                      "Quelle; Dateiname [name] behält den Originalnamen."))
        hint.setObjectName("Dim")
        hint.setWordWrap(True)
        form.addRow("", hint)

        self.cmb_date = QComboBox()
        self.cmb_date.addItem(tr("Aufnahmedatum (EXIF) / Dateiname, sonst ältestes Dateidatum"), dates.AUTO)
        self.cmb_date.addItem(tr("Datum aus Dateiname, sonst wie oben"), dates.NAME)
        self.cmb_date.addItem(tr("Erstelldatum der Datei"), dates.CREATED)
        self.cmb_date.addItem(tr("Änderungsdatum der Datei"), dates.MODIFIED)
        form.addRow(tr("Datum aus:"), self.cmb_date)

        self.cmb_scope = QComboBox()
        self.cmb_scope.addItem(tr("Alle Dateien ohne überzählige Dubletten"),
                               planner.SCOPE_UNIQUE)
        self.cmb_scope.addItem(tr("Nur die überzähligen Dubletten"),
                               planner.SCOPE_DUPLICATES)
        form.addRow(tr("Welche Dateien:"), self.cmb_scope)
        self.chk_similar = QCheckBox(
            tr("Ähnliche Bilder (Kategorie C) als eigene Dateien behandeln"))
        self.chk_similar.setChecked(True)
        form.addRow("", self.chk_similar)

        self.cmb_mode = QComboBox()
        self.cmb_mode.addItem(tr("Verschieben"), mover.MOVE)
        self.cmb_mode.addItem(tr("Kopieren (Originale bleiben liegen)"), mover.COPY)
        form.addRow(tr("Aktion:"), self.cmb_mode)

        self.lbl_sample = QLabel("")
        self.lbl_sample.setWordWrap(True)
        form.addRow(tr("Beispiel:"), self.lbl_sample)

        self.lbl_folders = QLabel("")
        self.lbl_folders.setWordWrap(True)
        self.lbl_folders.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.lbl_folders)

        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels([tr("Quelle (bisher)"), tr("Ziel (neu)")])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        lay.addWidget(self.table, 1)
        self.lbl_summary = QLabel("")
        lay.addWidget(self.lbl_summary)

        buttons = QHBoxLayout()
        self.btn_undo = QPushButton(tr("Letzte Aktion rückgängig"))
        self.btn_preview = QPushButton(tr("Beispiele anzeigen"))
        self.btn_run = QPushButton(tr("Ausführen …"))
        self.btn_run.setObjectName("Primary")
        close = QPushButton(tr("Schließen"))
        buttons.addWidget(self.btn_undo)
        buttons.addStretch(1)
        for button in (self.btn_preview, self.btn_run, close):
            buttons.addWidget(button)
        lay.addLayout(buttons)

        self.btn_preview.clicked.connect(self.preview)
        self.btn_run.clicked.connect(self.run)
        self.btn_undo.clicked.connect(self.undo)
        close.clicked.connect(self.accept)
        for box in (self.cmb_folder, self.cmb_name):
            box.currentTextChanged.connect(self._invalidate)
        for box in (self.cmb_date, self.cmb_scope, self.cmb_mode):
            box.currentIndexChanged.connect(self._invalidate)
        self.ed_target.textChanged.connect(self._invalidate)
        self.chk_similar.toggled.connect(self._invalidate)
        self.lst_scans.itemChanged.connect(self._invalidate)
        self._invalidate()
        self._update_undo()

    # ------------------------------------------------------------------ inputs
    def _checked_scans(self) -> list:
        return [scan for row, scan in enumerate(self.scans)
                if self.lst_scans.item(row).checkState() == Qt.Checked]

    def _preset_box(self, presets, current: str) -> QComboBox:
        box = QComboBox()
        box.setEditable(True)
        box.setInsertPolicy(QComboBox.NoInsert)
        for index, (label, value) in enumerate(presets):
            box.addItem(value)
            box.setItemData(index, tr(label), Qt.ToolTipRole)
        box.setCurrentText(current)
        return box

    def _pick(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, tr("Zielverzeichnis"),
                                                  self.ed_target.text())
        if folder:
            self.ed_target.setText(os.path.normpath(folder))

    def _invalidate(self, *_) -> None:
        self.operations = []
        ready = bool(self._checked_scans())
        self.btn_preview.setEnabled(ready)
        self.btn_run.setEnabled(ready and os.path.isabs(self._target()))
        self.table.setRowCount(0)
        self.lbl_summary.setText("")
        self._show_folders()
        from datetime import datetime
        when = datetime(2025, 10, 27, 14, 41, 10)
        parts = naming.folder_parts(self.cmb_folder.currentText(), when,
                                    "IMG_1234", [tr("Urlaub Italien"), tr("Tag 1")])
        parts.append(naming.file_name(self.cmb_name.currentText(), when,
                                      "IMG_1234", ".jpg"))
        self.lbl_sample.setText("\\".join(parts))

    def _progress(self, title: str):
        box = QProgressDialog(title, tr("Abbrechen"), 0, 100, self)
        box.setWindowModality(Qt.WindowModal)
        box.setMinimumDuration(300)

        def step(done: int, total: int) -> bool:
            box.setMaximum(max(total, 1))
            box.setValue(done)
            QApplication.processEvents()
            return not box.wasCanceled()

        return box, step

    # ------------------------------------------------------------------ planning
    def _target(self) -> str:
        return self.ed_target.text().strip().strip('"')

    def _source_folders(self) -> str:
        return "; ".join(dict.fromkeys(
            scan.folder for scan in self._checked_scans())) or "–"

    def _show_folders(self) -> None:
        target = self._target()
        self.lbl_folders.setText(
            tr('Quellordner: {}\nZielordner: {}').format(self._source_folders(), os.path.abspath(target) if target else '–'))

    def _select(self):
        return planner.select_files(
            self.ctx.repos, self.cmb_scope.currentData(),
            self.chk_similar.isChecked(),
            {scan.job_id for scan in self._checked_scans()})

    def _plan(self, files, several: bool):
        """Returns (operations, skipped) or None if the user cancelled."""
        box, step = self._progress(tr("Datumsangaben werden gelesen …"))
        operations, skipped = planner.plan(
            files, os.path.abspath(self._target()),
            self.cmb_folder.currentText(), self.cmb_name.currentText(),
            self.cmb_date.currentData(), step,
            {s.id: s.label for s in self.ctx.repos.sources.list_all()},
            several)
        cancelled = box.wasCanceled()
        box.close()
        return None if cancelled else (operations, skipped)

    def _check_target(self) -> bool:
        if os.path.isabs(self._target()):
            return True
        QMessageBox.information(self, tr("Einsortieren"),
                                tr("Bitte ein Zielverzeichnis wählen."))
        return False

    # ------------------------------------------------------------------ actions
    def preview(self) -> None:
        """Show a few examples; only those files are read."""
        if not self._check_target():
            return
        files = self._select()
        several = len({f.source_id for f in files}) > 1
        result = self._plan(files[:SAMPLE_SCAN], several)
        if result is None:
            return
        shown = result[0][:SAMPLE_ROWS]
        self.table.setRowCount(len(shown))
        for row, op in enumerate(shown):
            for column, path in enumerate((op.source, op.target)):
                item = QTableWidgetItem(path)
                item.setToolTip(path)
                self.table.setItem(row, column, item)
        self.lbl_summary.setText(
            tr('{} Beispiele · {} Dateien ausgewählt').format(len(shown), len(files)))

    def run(self) -> None:
        """Plan all files, confirm once, then execute. No preview needed."""
        if not self._check_target():
            return
        mode = self.cmb_mode.currentData()
        target = os.path.abspath(self._target())
        verb = "verschoben" if mode == mover.MOVE else "kopiert"
        files = self._select()
        result = self._plan(files, len({f.source_id for f in files}) > 1)
        if result is None:
            return
        self.operations, skipped = result
        note = (tr('{} übersprungen (fehlt oder liegt schon richtig)').format(skipped)
                if skipped else "")
        if not self.operations:
            QMessageBox.information(
                self, tr("Einsortieren"),
                tr("Keine Dateien einzusortieren.") + (f"\n{note}" if note else ""))
            return
        names = ", ".join(scans.scan_name(scan)
                          for scan in self._checked_scans())
        size = sum(op.size for op in self.operations) / 1024 ** 2
        examples = "\n\n".join(f"{op.source}\n  → {op.target}"
                               for op in self.operations[:CONFIRM_ROWS])
        answer = QMessageBox.question(
            self, tr("Einsortieren"),
            tr('{} Dateien ({:.0f} MB) werden {}.').format(len(self.operations), size, verb)
            + (f"\n{note}" if note else "")
            + tr('\n\nScans: {}\nQuellordner: {}\nZielordner: {}\n\nBeispiele:\n{}\n\nNichts wird überschrieben. Fortfahren?').format(names, self._source_folders(), target, examples),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        settings = self.ctx.repos.settings
        settings.set("organize_target", target)
        settings.set("organize_folder", self.cmb_folder.currentText())
        settings.set("organize_name", self.cmb_name.currentText())
        box = TransferProgress(tr("Dateien werden einsortiert …"), self)
        box.show()
        done, errors, _journal = mover.execute(
            self.ctx.repos, self.ctx.paths, self.operations, target, mode,
            box.step, box.file_step)
        box.close()
        self._invalidate()
        self._update_undo()
        self._report(tr('{} Dateien {}.').format(done, verb), errors)

    def undo(self) -> None:
        journal = mover.last_journal(self.ctx.paths)
        if not journal:
            return
        answer = QMessageBox.question(
            self, tr("Rückgängig"), tr("Die letzte Einsortier-Aktion zurücknehmen?"),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        box = TransferProgress(tr("Wird zurückgenommen …"), self)
        box.show()
        done, errors = mover.undo(self.ctx.repos, self.ctx.paths, journal,
                                  box.step, box.file_step)
        box.close()
        self._invalidate()
        self._update_undo()
        self._report(tr('{} Dateien zurückgenommen.').format(done), errors)

    def _report(self, text: str, errors: list[str]) -> None:
        if errors:
            text += tr('\n\n{} Fehler:\n').format(len(errors)) + "\n".join(errors[:10])
        QMessageBox.information(self, tr("Einsortieren"), text)
        self.lbl_summary.setText(text.split("\n")[0])

    def _update_undo(self) -> None:
        self.btn_undo.setEnabled(mover.last_journal(self.ctx.paths) is not None)
