# -*- coding: utf-8 -*-
"""PagedTable — generische SQL-gepaggte Tabelle (virtuelle Liste).

`fetch(offset, limit) -> (rows: list[tuple], total: int)` liefertZeilen;
Spalten: (Titel, render-Funktion row->str, Breite). Nav-Leiste unten.
Blatt nur die aktuelle Seite in der GUI — 60.000+ Zeilen kein Problem.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QModelIndex, QAbstractTableModel, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel,
    QPushButton, QSizePolicy, QTableView, QVBoxLayout, QWidget,
)
from app.core.i18n import tr

Column = tuple[str, Callable, int]  # (Titel, Render, Breite)


class PagedModel(QAbstractTableModel):
    def __init__(self, fetch: Callable[[int, int], tuple[list, int]],
                 columns: list[Column], page_size: int = 200) -> None:
        super().__init__()
        self._fetch = fetch
        self._columns = columns
        self.page_size = page_size
        self.page = 0
        self.total = 0
        self.rows: list = []
        # None = no check boxes; else the ticked keys (row[0]), across pages
        self.checked: set | None = None
        self.row_color = None     # optional: row -> (background, text) or None
        self.reload()

    # ------------------------------------------------------------------ Model
    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._columns)

    def data(self, index: QModelIndex, role=int) -> object:
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        if role in (Qt.BackgroundRole, Qt.ForegroundRole) and self.row_color:
            colors = self.row_color(row)
            if colors:
                return QColor(colors[0 if role == Qt.BackgroundRole else 1])
            return None
        if (role == Qt.CheckStateRole and self.checked is not None
                and index.column() == 0):
            return Qt.Checked if row[0] in self.checked else Qt.Unchecked
        if role in (Qt.DisplayRole, Qt.ToolTipRole):
            try:
                return self._columns[index.column()][1](row)
            except Exception:  # noqa: BLE001
                return "–"
        if role == Qt.UserRole:
            return row
        return None

    def flags(self, index: QModelIndex):
        flags = super().flags(index)
        if self.checked is not None and index.column() == 0:
            flags |= Qt.ItemIsUserCheckable
        return flags

    def setData(self, index: QModelIndex, value, role=Qt.EditRole) -> bool:
        if (role != Qt.CheckStateRole or self.checked is None
                or not index.isValid()):
            return False
        key = self.rows[index.row()][0]
        if Qt.CheckState(value) == Qt.Checked:
            self.checked.add(key)
        else:
            self.checked.discard(key)
        self.dataChanged.emit(index, index, [role])
        self.checkedChanged.emit()
        return True

    def set_checked(self, keys: set) -> None:
        self.checked = set(keys)
        if self.rows:
            self.dataChanged.emit(self.index(0, 0),
                                  self.index(len(self.rows) - 1, 0),
                                  [Qt.CheckStateRole])
        self.checkedChanged.emit()

    def headerData(self, section: int, orientation, role=int):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return self._columns[section][0]
        return super().headerData(section, orientation, role)

    # ------------------------------------------------------------------ Paging
    def reload(self) -> None:
        self.layoutAboutToBeChanged.emit()
        offset = self.page * self.page_size
        self.rows, self.total = self._fetch(offset, self.page_size)
        self.layoutChanged.emit()
        self.pageChanged.emit(self.page, self.page_count(), self.total)

    def goto(self, page: int) -> None:
        page = max(0, min(page, self.page_count() - 1))
        if page != self.page:
            self.page = page
            self.reload()

    def next(self) -> None:
        self.goto(self.page + 1)

    def prev(self) -> None:
        self.goto(self.page - 1)

    def page_count(self) -> int:
        return max(1, (self.total + self.page_size - 1) // self.page_size)

    pageChanged = Signal(int, int, int)  # Seite, Seiten, Gesamt
    checkedChanged = Signal()


class PagedTable(QWidget):
    """Tabelle + Navigationsleiste + optionaler Filter-Combo."""

    rowActivated = Signal(object)   # Doppelklick → Rohzeile

    def __init__(self, fetch: Callable[[int, int], tuple[list, int]],
                 columns: list[Column], page_size: int = 200,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.model = PagedModel(fetch, columns, page_size)

        self.view = QTableView()
        self.view.setModel(self.model)
        self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view.setSelectionMode(QAbstractItemView.SingleSelection)
        self.view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.view.verticalHeader().setVisible(False)
        self.view.setAlternatingRowColors(True)
        self.view.doubleClicked.connect(
            lambda idx: self.rowActivated.emit(self.model.rows[idx.row()]))
        hdr = self.view.horizontalHeader()
        hdr.setSectionResizeMode(QHeaderView.Interactive)
        hdr.setStretchLastSection(True)
        for i, (_t, _f, w) in enumerate(columns):
            self.view.setColumnWidth(i, w)

        # Nav-Leiste
        self.btn_first = QPushButton("«")
        self.btn_prev = QPushButton(tr("‹ Zurück"))
        self.btn_next = QPushButton(tr("Weiter ›"))
        self.btn_last = QPushButton("»")
        for b in (self.btn_first, self.btn_prev, self.btn_next, self.btn_last):
            b.setMinimumWidth(110 if b is not self.btn_first and b is not self.btn_last else 44)
        self.lbl_page = QLabel()
        self.lbl_total = QLabel()
        self.lbl_total.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)

        nav = QHBoxLayout()
        nav.addWidget(self.btn_first)
        nav.addWidget(self.btn_prev)
        nav.addStretch(1)
        nav.addWidget(self.lbl_page)
        nav.addStretch(1)
        nav.addWidget(self.lbl_total)
        nav.addStretch(1)
        nav.addWidget(self.btn_next)
        nav.addWidget(self.btn_last)

        self.btn_first.clicked.connect(lambda: self.model.goto(0))
        self.btn_last.clicked.connect(lambda: self.model.goto(self.model.page_count() - 1))
        self.btn_prev.clicked.connect(self.model.prev)
        self.btn_next.clicked.connect(self.model.next)
        self.model.pageChanged.connect(self._update_nav)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.view)
        lay.addLayout(nav)
        self._update_nav(self.model.page, self.model.page_count(), self.model.total)

    def selected_row(self):
        idx = self.view.selectionModel().currentIndex()
        return self.model.rows[idx.row()] if idx.isValid() else None

    def reload(self) -> None:
        self.model.reload()

    def _update_nav(self, page: int, pages: int, total: int) -> None:
        self.lbl_page.setText(tr('Seite {} / {}').format(page + 1, pages))
        self.lbl_total.setText(tr('{:,} Zeilen').format(total).replace(",", "."))
        self.btn_prev.setEnabled(page > 0)
        self.btn_first.setEnabled(page > 0)
        self.btn_next.setEnabled(page < pages - 1)
        self.btn_last.setEnabled(page < pages - 1)