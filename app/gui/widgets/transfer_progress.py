# -*- coding: utf-8 -*-
"""Progress dialog with an overall bar and a bar for the current file."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton,
    QVBoxLayout, QWidget,
)

from app.core.i18n import tr

VIDEO_SUFFIXES = {".mp4", ".mts", ".m2ts", ".mov", ".avi", ".mkv"}
PHASES = {"copy": "Kopieren", "verify_copy": "Kopie prüfen",
          "verify_source": "Original prüfen"}


def _size(value: float) -> str:
    if value >= 1024 ** 3:
        return f"{value / 1024 ** 3:.2f} GB"
    return f"{value / 1024 ** 2:.1f} MB"


class TransferProgress(QDialog):
    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Media Duplicate Manager")
        self.setWindowModality(Qt.WindowModal)
        self.setFixedWidth(560)
        self._canceled = False

        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(title))
        self.lbl_total = QLabel()
        self.bar_total = QProgressBar()
        self.lbl_file = QLabel()
        self.lbl_file.setWordWrap(True)
        self.bar_file = QProgressBar()
        self.bar_file.setRange(0, 1000)
        for widget in (self.lbl_total, self.bar_total,
                       self.lbl_file, self.bar_file):
            lay.addWidget(widget)
        buttons = QHBoxLayout()
        buttons.addStretch()
        self.btn_cancel = QPushButton(tr("Abbrechen"))
        self.btn_cancel.clicked.connect(self.reject)
        buttons.addWidget(self.btn_cancel)
        lay.addLayout(buttons)

    def reject(self) -> None:  # button, Escape and the close button
        """Stop after the current file; the dialog stays until then."""
        self._canceled = True
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.setText(tr("Stoppt nach dieser Datei …"))

    def wasCanceled(self) -> bool:
        return self._canceled

    def step(self, done: int, total: int) -> bool:
        self.bar_total.setMaximum(max(total, 1))
        self.bar_total.setValue(done)
        self.lbl_total.setText(
            tr("Datei {} von {}").format(min(done + 1, total), total))
        QApplication.processEvents()
        return not self._canceled

    def file_step(self, path: str, phase: str, done: int, total: int) -> None:
        video = os.path.splitext(path)[1].lower() in VIDEO_SUFFIXES
        kind = tr("Videodatei") if video else tr("Bild")
        # total covers three passes over the file (copy and two checks)
        text = f"{kind} · {os.path.basename(path)} · {_size(total / 3)}"
        if phase in PHASES:
            text += f" · {tr(PHASES[phase])}"
        self.lbl_file.setText(text)
        self.bar_file.setValue(int(1000 * done / total) if total else 0)
        QApplication.processEvents()
