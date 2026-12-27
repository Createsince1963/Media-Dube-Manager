"""Licences: overview table and full texts."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox, QDialog, QHeaderView, QLabel, QPlainTextEdit, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from app.core import licenses
from app.core.i18n import tr
from app.gui.app_context import AppContext


class LicenseDialog(QDialog):
    def __init__(self, ctx: AppContext, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Lizenzen"))
        self.resize(900, 700)
        lay = QVBoxLayout(self)
        own = licenses.app_license(ctx.paths.resource_dir)
        first = own.strip().splitlines()[0] if own.strip() else tr("noch nicht festgelegt")
        head = QLabel(tr("Lizenz dieser App: {}").format(first))
        head.setWordWrap(True)
        lay.addWidget(head)

        self.table = QTableWidget(len(licenses.COMPONENTS), 3)
        self.table.setHorizontalHeaderLabels([tr("Bestandteil"), tr("Lizenz"), tr("Verwendung")])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        for row, values in enumerate(licenses.COMPONENTS):
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(value))
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.setColumnWidth(1, 260)
        self.table.setColumnWidth(2, 200)
        lay.addWidget(self.table, 1)

        self.texts = licenses.all_texts(ctx.paths.resource_dir)
        if own:
            self.texts = {"Media Duplicate Manager": own, **self.texts}
        self.choice = QComboBox()
        self.choice.addItems(list(self.texts))
        lay.addWidget(self.choice)
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        lay.addWidget(self.view, 2)
        self.choice.currentTextChanged.connect(
            lambda name: self.view.setPlainText(self.texts.get(name, "")))
        self.view.setPlainText(self.texts.get(self.choice.currentText(), ""))
