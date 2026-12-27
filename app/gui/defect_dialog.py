"""Damaged files: separate check and optional move into a "defekt" folder."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from app.core.i18n import tr
from app.gui.app_context import AppContext
from app.gui.security_dialog import SecurityDialog
from app.organize import mover
from app.security import checks, defects


class DefectDialog(QDialog):
    def __init__(self, ctx: AppContext, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle(tr("Defekte Dateien"))
        self.resize(950, 560)
        lay = QVBoxLayout(self)
        self.info = QLabel()
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels([tr("Datei"), tr("Hinweis")])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.setColumnWidth(1, 380)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.btn_check = QPushButton(tr("Jetzt prüfen …"))
        self.btn_move = QPushButton(tr("Angehakte in Ordner „defekt“ verschieben …"))
        row.addWidget(self.btn_check)
        row.addWidget(self.btn_move)
        row.addStretch(1)
        lay.addLayout(row)
        self.btn_check.clicked.connect(self._check)
        self.btn_move.clicked.connect(self._move)
        self.refresh()

    def refresh(self) -> None:
        rows = defects.listing(self.ctx.repos)
        self.table.setRowCount(len(rows))
        for index, (file_id, path, reason) in enumerate(rows):
            for column, text in enumerate((path, reason)):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                item.setBackground(QColor(defects.RED))
                item.setForeground(QColor(defects.ON_RED))
                if column == 0:
                    item.setData(Qt.UserRole, file_id)
                    item.setCheckState(Qt.Checked)
                self.table.setItem(index, column, item)
        self.info.setText(tr("{} Dateien sind als defekt markiert. Eine Meldung ist ein Hinweis: "
                             "bitte ansehen, bevor du verschiebst.").format(len(rows)))
        self.btn_move.setEnabled(bool(rows))

    def checked_ids(self) -> list[int]:
        items = (self.table.item(r, 0) for r in range(self.table.rowCount()))
        return [i.data(Qt.UserRole) for i in items if i.checkState() == Qt.Checked]

    def _check(self) -> None:
        SecurityDialog(self.ctx, self, only="damaged").exec()
        self.refresh()

    def _move(self) -> None:
        repos = self.ctx.repos
        chosen_ids = self.checked_ids()
        title = tr("Defekte Dateien")
        if not chosen_ids:
            return
        chosen = QFileDialog.getExistingDirectory(
            self, tr("Wo soll der Ordner „defekt“ liegen? (außerhalb der Quellen)"),
            repos.settings.get("defect_folder", ""))
        if not chosen:
            return
        folder = defects.target_folder(chosen)
        if defects.inside_source(repos, folder):
            QMessageBox.warning(self, title, tr("Der Ablageordner darf nicht in einer Quelle liegen."))
            return
        text = tr("{} Dateien werden nach\n{}\nverschoben. Nichts wird gelöscht. Fortfahren?").format(
            len(chosen_ids), folder)
        if QMessageBox.question(self, title, text, QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) != QMessageBox.Yes:
            return
        repos.settings.set("defect_folder", os.path.dirname(folder))
        done, errors, _ = mover.execute(repos, self.ctx.paths,
                                        defects.plan_move(repos, folder, chosen_ids),
                                        folder, mover.REMOVE)
        message = tr("{} Dateien verschoben. Zurück über „In Zielordner einsortieren“ → Rückgängig.").format(done)
        if errors:
            message += tr("\n\n{} Fehler:\n").format(len(errors)) + "\n".join(errors[:10])
        QMessageBox.information(self, title, message)
        self.refresh()
