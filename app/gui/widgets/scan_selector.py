# -*- coding: utf-8 -*-
"""Shared scan choice for the views: current scan by default, more on demand."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMenu, QPushButton,
    QWidget, QWidgetAction,
)

from app.gui.app_context import AppContext
from app.organize import scans
from app.core.i18n import tr


class ScanSelector(QWidget):
    changed = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.entries: list[scans.ScanEntry] = []
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(QLabel("Scans:"))
        self.button = QPushButton()
        menu = QMenu(self.button)
        self.list = QListWidget()      # stays open while several are ticked
        self.list.setMinimumSize(760, 180)
        action = QWidgetAction(menu)
        action.setDefaultWidget(self.list)
        menu.addAction(action)
        self.button.setMenu(menu)
        menu.aboutToShow.connect(self.refresh)
        lay.addWidget(self.button)
        self.btn_current = QPushButton(tr("Nur aktueller"))
        self.btn_all = QPushButton(tr("Alle Scans"))
        lay.addWidget(self.btn_current)
        lay.addWidget(self.btn_all)
        lay.addStretch(1)
        self.list.itemChanged.connect(self._ticked)
        self.btn_current.clicked.connect(lambda: self._choose(None))
        self.btn_all.clicked.connect(
            lambda: self._choose({e.job_id for e in self.entries}))
        self.refresh()

    def refresh(self) -> None:
        self.entries = scans.list_scans(self.ctx.repos)
        picked = scans.effective_ids(self.entries, self.ctx.scan_choice)
        self.list.blockSignals(True)
        self.list.clear()
        for index, entry in enumerate(self.entries):
            item = QListWidgetItem(scans.scan_text(entry, index == 0))
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            item.setCheckState(
                Qt.Checked if entry.job_id in picked else Qt.Unchecked)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self._update_text(picked)

    def _update_text(self, picked: set) -> None:
        names = [scans.scan_name(e) for e in self.entries if e.job_id in picked]
        if not self.entries:
            text = tr("noch keine")
        elif len(picked) == 1 and self.entries[0].job_id in picked:
            text = tr('aktuell – {} · {}').format(names[0], self.entries[0].folder)
        elif len(picked) == len(self.entries):
            text = tr('alle ({})').format(len(picked))
        else:
            text = ", ".join(names)
        self.button.setText(text)

    def _ticked(self, _item) -> None:
        picked = {e.job_id for row, e in enumerate(self.entries)
                  if self.list.item(row).checkState() == Qt.Checked}
        self._choose(picked or None)    # nothing ticked: back to current

    def _choose(self, chosen: set | None) -> None:
        # "only the current one" keeps following newer scans
        if chosen and self.entries and chosen == {self.entries[0].job_id}:
            chosen = None
        self.ctx.scan_choice = chosen
        self.refresh()
        self.changed.emit()
