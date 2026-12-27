# -*- coding: utf-8 -*-
"""Drop hint placed in the free area below the rows of a table view."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QLabel, QTableView

from app.core.i18n import tr

WIDTH = 350
MIN_HEIGHT = 80
MARGIN = 12


class DropZone(QLabel):
    """Display only: the drop itself is handled by the page."""

    def __init__(self, view: QTableView) -> None:
        super().__init__(tr("Ordner hierher ziehen"), view.viewport())
        self._view = view
        self.setAlignment(Qt.AlignCenter)
        self.setWordWrap(True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.highlight(False)
        view.viewport().installEventFilter(self)
        model = view.model()
        model.layoutChanged.connect(self.place)
        model.modelReset.connect(self.place)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() in (QEvent.Resize, QEvent.Show):
            self.place()
        return False

    def place(self, *_args) -> None:
        rows = self._view.model().rowCount()
        top = sum(self._view.rowHeight(row) for row in range(rows)) + MARGIN
        area = self._view.viewport()
        height = area.height() - top - MARGIN
        self.setGeometry(MARGIN, top, min(WIDTH, area.width() - 2 * MARGIN), height)
        # Hidden when the rows leave no room; dropping still works on the page.
        self.setVisible(height >= MIN_HEIGHT)

    def highlight(self, active: bool) -> None:
        color = "#22d3ee" if active else "#6b7aa8"
        self.setStyleSheet(f"QLabel {{ border: 2px dashed {color}; border-radius: 10px;"
                           f" color: {color}; background: transparent; }}")
