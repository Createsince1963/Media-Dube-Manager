"""History of all file actions, with undo (newest first)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
    QProgressDialog, QPushButton, QSplitter, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from app.gui.app_context import AppContext
from app.organize import mover
from app.core.i18n import tr

MODES = {mover.MOVE: "Verschoben", mover.COPY: "Kopiert",
         mover.REMOVE: "Entfernt (in Ordner verschoben)"}
DETAIL_ROWS = 1000


def scan_running(widget: QWidget) -> bool:
    page = getattr(widget.window(), "page_scans", None)
    worker = getattr(page, "worker", None)
    return bool(worker and worker.isRunning())


def _table(headers: list[str]) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setEditTriggers(QTableWidget.NoEditTriggers)
    table.setSelectionBehavior(QTableWidget.SelectRows)
    table.setSelectionMode(QTableWidget.SingleSelection)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setStretchLastSection(True)
    return table


class HistoryPage(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.runs: list[dict] = []
        lay = QVBoxLayout(self)
        hint = QLabel(tr("Jedes Verschieben, Kopieren und Entfernen. Rückgängig "
                      "geht der Reihe nach, die neueste Aktion zuerst."))
        hint.setObjectName("Dim")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        split = QSplitter(Qt.Vertical)
        self.table = _table([tr("Datum"), tr("Aktion"), tr("Dateien"), "Status", tr("Ziel")])
        self.details = _table([tr("Von"), tr("Nach")])
        self.details.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        split.addWidget(self.table)
        split.addWidget(self.details)
        lay.addWidget(split, 1)

        buttons = QHBoxLayout()
        self.btn_undo = QPushButton(tr("Rückgängig"))
        self.btn_undo.setObjectName("Primary")
        self.btn_refresh = QPushButton(tr("Aktualisieren"))
        buttons.addWidget(self.btn_undo)
        buttons.addStretch(1)
        buttons.addWidget(self.btn_refresh)
        lay.addLayout(buttons)

        self.table.itemSelectionChanged.connect(self._show_details)
        self.btn_undo.clicked.connect(self.undo)
        self.btn_refresh.clicked.connect(self.refresh)
        self.refresh()

    def _next_run(self) -> int:
        """Row of the run that can be undone now, -1 if none."""
        return next((i for i, run in enumerate(self.runs)
                     if not run["undone"]), -1)

    def refresh(self) -> None:
        self.runs = mover.history(self.ctx.paths)
        self.table.setRowCount(len(self.runs))
        for row, run in enumerate(self.runs):
            cells = [run["when"].strftime("%d.%m.%Y %H:%M:%S"),
                     tr(MODES.get(run["mode"], run["mode"])), str(run["count"]),
                     tr("zurückgenommen") if run["undone"] else tr("ausgeführt"),
                     run["target"]]
            for column, text in enumerate(cells):
                self.table.setItem(row, column, QTableWidgetItem(text))
        for column, width in enumerate((200, 280, 90, 160)):
            self.table.setColumnWidth(column, width)
        self.details.setRowCount(0)
        if self.runs:
            self.table.selectRow(max(self._next_run(), 0))
        # not only via the signal: the same row may still be selected
        self._show_details()

    def _update_button(self) -> None:
        row = self.table.currentRow()
        self.btn_undo.setEnabled(row >= 0 and row == self._next_run())

    def _show_details(self) -> None:
        row = self.table.currentRow()
        entries = (self.runs[row]["entries"][:DETAIL_ROWS]
                   if 0 <= row < len(self.runs) else [])
        self.details.setRowCount(len(entries))
        for index, entry in enumerate(entries):
            self.details.setItem(index, 0, QTableWidgetItem(entry["from"]))
            self.details.setItem(index, 1, QTableWidgetItem(entry["to"]))
        self._update_button()

    def undo(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row != self._next_run():
            return
        if scan_running(self):
            QMessageBox.information(self, tr("Verlauf"),
                                    tr("Bitte erst den laufenden Scan beenden."))
            return
        run = self.runs[row]
        if QMessageBox.question(
                self, "Rückgängig",
                f"{tr(MODES.get(run['mode'], run['mode']))}: {run['count']} "
                "Dateien zurücknehmen?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No) != QMessageBox.Yes:
            return
        box = QProgressDialog(tr("Wird zurückgenommen …"), tr("Abbrechen"), 0, 100, self)
        box.setWindowModality(Qt.WindowModal)

        def step(done: int, total: int) -> bool:
            box.setMaximum(max(total, 1))
            box.setValue(done)
            QApplication.processEvents()
            return not box.wasCanceled()

        done, errors = mover.undo(self.ctx.repos, self.ctx.paths,
                                  run["path"], step)
        box.close()
        text = tr('{} Dateien zurückgenommen.').format(done)
        if errors:
            text += (tr('\n\n{} Fehler:\n').format(len(errors)) + "\n".join(errors[:10])
                     + tr("\n\nEintrag trotzdem abschließen, damit ältere "
                       "Aktionen zurückgenommen werden können?"))
            if QMessageBox.question(
                    self, "Verlauf", text, QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No) == QMessageBox.Yes:
                mover.close_run(run["path"])
        else:
            QMessageBox.information(self, tr("Verlauf"), text)
        self.refresh()
