# -*- coding: utf-8 -*-
"""Mouse controls: keep or remove a file, and carry out the removal."""
from __future__ import annotations

import os

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QMessageBox, QPushButton, QWidget,
)

from app.gui.app_context import AppContext
from app.organize import marks, mover, scans
from app.core.i18n import tr


class MarkButtons(QWidget):
    changed = Signal()

    def __init__(self, ctx: AppContext, file_id: int = 0,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.file_id = 0
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.btn_keep = QPushButton(tr("✓ Behalten"))
        self.btn_remove = QPushButton(tr("✗ Entfernen"))
        for button, value in ((self.btn_keep, marks.KEEP),
                              (self.btn_remove, marks.REMOVE)):
            button.setObjectName("Keep" if value == marks.KEEP else "Remove")
            button.setCheckable(True)
            button.clicked.connect(lambda checked, v=value: self._set(v if checked else ""))
            lay.addWidget(button)
        self.set_file(file_id)

    def set_file(self, file_id: int) -> None:
        self.file_id = file_id or 0
        self.setEnabled(bool(self.file_id))
        mark = marks.get_mark(self.ctx.repos, self.file_id) if self.file_id else ""
        self.btn_keep.setChecked(mark == marks.KEEP)
        self.btn_remove.setChecked(mark == marks.REMOVE)

    def _set(self, value: str) -> None:
        marks.set_mark(self.ctx.repos, self.file_id, value)
        self.set_file(self.file_id)
        self.changed.emit()


def remove_marked(ctx: AppContext, parent: QWidget) -> bool:
    """Ask for the folder, confirm, move. True if files were moved."""
    repos = ctx.repos
    # only files that are shown right now are moved
    visible = scans.file_ids(repos, ctx.scan_filter())
    count = len(visible.intersection(marks.marked_ids(repos)))
    if not count:
        QMessageBox.information(parent, tr("Entfernen"), tr("Nichts zum Entfernen markiert."))
        return False
    sources = repos.sources.list_all()
    start = repos.settings.get("remove_folder", "")
    if not start and sources:
        start = sources[0].root_path.rstrip("\\/") + tr("_Entfernt")
        start = os.path.dirname(start)
    folder = QFileDialog.getExistingDirectory(
        parent, tr("Ablageordner für entfernte Dateien (außerhalb der Quellen)"), start)
    if not folder:
        return False
    norm = os.path.normcase(os.path.abspath(folder)) + os.sep
    for source in sources:
        root = os.path.normcase(os.path.abspath(source.root_path)).rstrip("\\/") + os.sep
        if norm.startswith(root):
            QMessageBox.warning(parent, tr("Entfernen"),
                                tr("Der Ablageordner darf nicht in einer Quelle liegen."))
            return False
    text = tr('{} markierte Dateien werden nach\n{}\nverschoben.').format(count, folder)
    empty = marks.groups_losing_all(repos, visible)
    if empty:
        text += (tr('\n\nAchtung: In {} Gruppen bleibt KEINE Datei übrig.').format(empty))
    text += tr("\n\nNichts wird endgültig gelöscht. Fortfahren?")
    if QMessageBox.question(parent, "Entfernen", text,
                            QMessageBox.Yes | QMessageBox.No,
                            QMessageBox.No) != QMessageBox.Yes:
        return False
    repos.settings.set("remove_folder", folder)
    done, errors, _ = mover.execute(repos, ctx.paths, marks.plan_removal(repos, folder, visible),
                                    folder, mover.REMOVE)
    message = tr('{} Dateien verschoben. Zurück über „In Zielordner einsortieren“ → Rückgängig.').format(done)
    if errors:
        message += tr('\n\n{} Fehler:\n').format(len(errors)) + "\n".join(errors[:10])
    QMessageBox.information(parent, tr("Entfernen"), message)
    return done > 0
