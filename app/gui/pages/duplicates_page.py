# -*- coding: utf-8 -*-
"""Dubletten-Seite: Gruppenliste (Kategorie-Filter), Mitglieder,
Original-Vorschlag, Entscheidungen, optionale KI-Bewertung."""
from __future__ import annotations

import os
from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication, QComboBox, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QMessageBox, QPushButton,
    QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from app.core import dates
from app.core.categories import KIND_FILTERS, title
from app.core.models import DecisionKind, DuplicateCategory
from app.gui.app_context import AppContext
from app.gui.organize_dialog import OrganizeDialog
from app.gui.widgets.category_bar import CategoryBar
from app.gui.widgets.group_preview import GroupPreview
from app.gui.widgets.mark_buttons import remove_marked
from app.gui.widgets.paged_table import PagedTable
from app.organize import marks
from app.organize.planner import redundant_ids
from app.core.i18n import tr
from app.security import defects
from PySide6.QtGui import QColor


FOLDER_COLUMN = 3


class DuplicatesPage(QWidget):
    open_in_viewer = Signal(int)   # file_id

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._sort: tuple[int, bool] | None = None   # (column, descending)
        self._job_ids: set | None = None             # of the listed rows
        self._date_cache: dict[tuple[str, float], tuple] = {}
        lay = QVBoxLayout(self)

        self.categories = CategoryBar(ctx)
        self.categories.selected.connect(self._select_category)
        lay.addWidget(self.categories)

        # Filter
        top = QHBoxLayout()
        top.addWidget(QLabel(tr("Kategorie:")))
        self.cmb_cat = QComboBox()
        self.cmb_cat.addItem(tr("Alle"), None)
        for cat in DuplicateCategory:
            self.cmb_cat.addItem(f"{cat.value} · {title(cat.value)}", cat)
        top.addWidget(self.cmb_cat)
        self.cmb_kind = QComboBox()
        for label, kind in KIND_FILTERS:
            self.cmb_kind.addItem(tr(label), kind)
        top.addWidget(self.cmb_kind)
        self.chk_pending = QComboBox()
        self.chk_pending.addItem(tr("Alle Gruppen"), False)
        self.chk_pending.addItem(tr("Nur ohne Entscheidung"), True)
        top.addWidget(self.chk_pending)
        top.addStretch(1)
        self.btn_organize = QPushButton(tr("In Zielordner einsortieren …"))
        self.btn_organize.setObjectName("Primary")
        self.btn_organize.clicked.connect(self._organize)
        top.addWidget(self.btn_organize)
        self.btn_remove = QPushButton(tr("Markierte entfernen …"))
        self.btn_remove.clicked.connect(self._remove_marked)
        top.addWidget(self.btn_remove)
        self.btn_folder = QPushButton(tr("Ordner ▸"))
        self.btn_folder.setCheckable(True)
        self.btn_folder.setToolTip(tr("Ordner-Spalte ein- oder ausblenden"))
        self.btn_folder.toggled.connect(self._show_folder)
        top.addWidget(self.btn_folder)
        self.btn_refresh = QPushButton(tr("Aktualisieren"))
        top.addWidget(self.btn_refresh)
        lay.addLayout(top)

        # bulk actions for the ticked groups
        bulk = QHBoxLayout()
        self.lbl_checked = QLabel()
        bulk.addWidget(self.lbl_checked)
        self.btn_check_all = QPushButton(tr("Alle Ergebnisse anhaken"))
        self.btn_check_page = QPushButton(tr("Seite anhaken"))
        self.btn_check_none = QPushButton(tr("Keine"))
        self.btn_bulk_accept = QPushButton(tr("Angehakte bestätigen"))
        self.btn_bulk_mark = QPushButton(tr("Bestätigen + Dubletten markieren"))
        self.btn_bulk_unmark = QPushButton(tr("Markierung aufheben"))
        self.btn_bulk_ignore = QPushButton(tr("Ignorieren"))
        for button in (self.btn_check_all, self.btn_check_page,
                       self.btn_check_none):
            bulk.addWidget(button)
        bulk.addStretch(1)
        self._bulk_actions = (self.btn_bulk_accept, self.btn_bulk_mark,
                              self.btn_bulk_unmark, self.btn_bulk_ignore)
        for button in self._bulk_actions:
            bulk.addWidget(button)
        lay.addLayout(bulk)

        split = QSplitter(Qt.Horizontal)
        lay.addWidget(split, 1)

        # Gruppen
        self.table = PagedTable(
            self._fetch,
            [("ID", lambda r: str(r[0]), 80),
             (tr("Kat."), lambda r: r[1], 45),
             (tr("Dateiname (Original)"), lambda r: r[2], 220),
             (tr("Ordner"), lambda r: r[7], 260),
             (tr("Erstellt"), lambda r: r[6], 130),
             (tr("Anzahl"), lambda r: str(r[3]), 70),
             (tr("Entsch."), self._status, 210)],
            page_size=100)
        split.addWidget(self.table)
        self.table.model.set_checked(set())
        self.table.view.setColumnHidden(FOLDER_COLUMN, True)
        header = self.table.view.horizontalHeader()
        header.setSectionsClickable(True)
        header.sectionClicked.connect(self._sort_by)

        # Rechte Seite: Mitglieder + Aktionen
        right = QWidget()
        rl = QVBoxLayout(right)
        box = QGroupBox(tr("Mitglieder der Gruppe"))
        ml = QVBoxLayout(box)
        self.tbl_members = QTableWidget(0, 7)
        self.tbl_members.setHorizontalHeaderLabels(
            ["ID", tr("Dateiname"), tr("Erstellt"), tr("Geändert"), tr("Größe"), tr("Rolle"),
             tr("Ordner")])
        self.tbl_members.horizontalHeader().setStretchLastSection(True)
        self.tbl_members.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tbl_members.setSelectionBehavior(QTableWidget.SelectRows)
        ml.addWidget(self.tbl_members)
        self.preview = GroupPreview(ctx)
        self.preview.open_requested.connect(self.open_in_viewer)
        # the status column is computed on paint
        self.preview.marks_changed.connect(
            lambda: self.table.view.viewport().update())
        stack = QSplitter(Qt.Vertical)
        stack.addWidget(self.preview)
        stack.addWidget(box)
        stack.setStretchFactor(0, 3)
        stack.setStretchFactor(1, 1)
        stack.setSizes([700, 250])
        rl.addWidget(stack, 1)

        acts = QGridLayout()
        self.btn_suggest = QPushButton(tr("Original vorschlagen"))
        self.btn_suggest.setObjectName("Primary")
        self.btn_accept = QPushButton(tr("Vorschlag bestätigen"))
        self.btn_ignore = QPushButton(tr("Gruppe ignorieren"))
        self.btn_ai = QPushButton(tr("KI bewerten"))
        self.btn_open = QPushButton(tr("Im Viewer vergleichen"))
        for i, btn in enumerate((self.btn_suggest, self.btn_accept,
                                 self.btn_open, self.btn_ignore, self.btn_ai)):
            acts.addWidget(btn, i // 3, i % 3)
        rl.addLayout(acts)
        self.lbl_ai = QLabel("")
        self.lbl_ai.setWordWrap(True)
        rl.addWidget(self.lbl_ai)
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        split.setSizes([640, 1500])

        self.table.view.selectionModel().currentRowChanged.connect(
            lambda cur, _prev: self._show_group(None) if cur.isValid() else None)
        self.table.rowActivated.connect(self._show_group)
        self.table.model.pageChanged.connect(lambda *_: self._clear_members())
        self.btn_suggest.clicked.connect(self._suggest_original)
        self.btn_accept.clicked.connect(self._accept)
        self.btn_ignore.clicked.connect(self._ignore)
        self.btn_ai.clicked.connect(self._ai_rate)
        self.btn_open.clicked.connect(self._open_viewer)
        self.btn_refresh.clicked.connect(self.refresh)
        self.table.model.checkedChanged.connect(self._update_checked)
        self.btn_check_all.clicked.connect(
            lambda: self.table.model.set_checked(self._matching_ids()))
        self.btn_check_page.clicked.connect(
            lambda: self.table.model.set_checked(
                self.table.model.checked
                | {row[0] for row in self.table.model.rows}))
        self.btn_check_none.clicked.connect(
            lambda: self.table.model.set_checked(set()))
        self.btn_bulk_accept.clicked.connect(lambda: self._bulk_accept(False))
        self.btn_bulk_mark.clicked.connect(lambda: self._bulk_accept(True))
        self.btn_bulk_unmark.clicked.connect(self._bulk_unmark)
        self.btn_bulk_ignore.clicked.connect(self._bulk_ignore)
        self._update_checked()
        self.cmb_cat.currentIndexChanged.connect(self.refresh)
        self.chk_pending.currentIndexChanged.connect(self.refresh)
        self.cmb_kind.currentIndexChanged.connect(self._kind_changed)

    # ------------------------------------------------------------------ Daten
    def _fetch(self, offset: int, limit: int):
        # Qt hands the str-enum back as a plain str.
        data = self.cmb_cat.currentData()
        cat = DuplicateCategory(data) if data else None
        only_pending = bool(self.chk_pending.currentData())
        job_ids = self.ctx.scan_filter()     # once, not once per group
        self._job_ids = job_ids
        query = (cat, only_pending, self.cmb_kind.currentData(), job_ids)
        groups = self.ctx.repos.groups
        if self._sort is None:
            rows, total = groups.list_paged(offset, limit, *query)
            return [self._row(g, job_ids)[0] for g in rows], total
        # sorting spans all pages: build every row, then cut out the page
        rows, total = groups.list_paged(0, -1, *query)
        column, descending = self._sort
        built = [self._row(g, job_ids) for g in rows]
        built.sort(key=lambda item: item[1][column], reverse=descending)
        return [item[0] for item in built[offset:offset + limit]], total

    # ------------------------------------------------------------------ Bulk
    def _matching_ids(self) -> set[int]:
        """Ids of all groups that fit the filters, over all pages."""
        data = self.cmb_cat.currentData()
        rows, _total = self.ctx.repos.groups.list_paged(
            0, -1, DuplicateCategory(data) if data else None,
            bool(self.chk_pending.currentData()), self.cmb_kind.currentData(),
            self.ctx.scan_filter())
        return {g["id"] for g in rows}

    def _update_checked(self) -> None:
        count = len(self.table.model.checked)
        self.lbl_checked.setText(tr('Angehakt: {}').format(count))
        for button in self._bulk_actions:
            button.setEnabled(count > 0)

    def _ask(self, text: str) -> bool:
        return QMessageBox.question(
            self, "Dubletten", text, QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No) == QMessageBox.Yes

    def _checked_members(self) -> set[int]:
        job_ids = self.ctx.scan_filter()
        return {m.id for gid in self.table.model.checked
                for m in self.ctx.repos.groups.members(gid, job_ids)}

    def _bulk_accept(self, mark: bool) -> None:
        repos = self.ctx.repos
        groups = [repos.groups.get(gid)
                  for gid in sorted(self.table.model.checked)]
        text = tr('{} Gruppen: Original-Vorschlag bestätigen?').format(len(groups))
        if mark:
            text = (tr('{} Gruppen bestätigen und die überzähligen Dubletten zum Entfernen markieren?\n\nEs wird noch nichts verschoben. „Behalten“ bleibt erhalten.').format(len(groups)))
        similar = sum(g["category"] in ("C", "E") for g in groups)
        if similar:
            text += (tr('\n\nAchtung: {} Gruppen sind „ähnlich“ oder „manuell prüfen“.').format(similar))
            if mark:
                text += tr(" Deren Bilder werden nicht automatisch markiert.")
        if not self._ask(text):
            return
        job_ids = self.ctx.scan_filter()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for g in groups:
                original = g["original_file_id"]
                if not original or g["decision"] == DecisionKind.KEEP_ORIGINAL.value:
                    continue
                repos.groups.set_decision(g["id"], DecisionKind.KEEP_ORIGINAL.value)
                for mf in repos.groups.members(g["id"], job_ids):
                    if mf.id != original:
                        repos.decisions.record(
                            g["id"], mf.id, DecisionKind.KEEP_ORIGINAL, original)
            if mark:    # judged per cluster, so one file of each always stays
                marks.mark_all_copies(
                    repos, redundant_ids(repos) & self._checked_members())
        finally:
            QApplication.restoreOverrideCursor()
        self.refresh()

    def _bulk_unmark(self) -> None:
        repos = self.ctx.repos
        for file_id in self._checked_members() & set(marks.marked_ids(repos)):
            marks.set_mark(repos, file_id, "")
        self.refresh()

    def _bulk_ignore(self) -> None:
        count = len(self.table.model.checked)
        if not self._ask(tr('{} Gruppen ignorieren?').format(count)):
            return
        for gid in self.table.model.checked:
            self.ctx.repos.groups.set_decision(gid, DecisionKind.IGNORE.value)
        self.refresh()

    def _row(self, g, job_ids: set) -> tuple[tuple, tuple]:
        """(display row, sort keys in column order) of one group."""
        members = self.ctx.repos.groups.members(g["id"], job_ids)
        first = next((m for m in members if m.id == g["original_file_id"]),
                     members[0] if members else None)
        name, folder, created, stamp = "–", "–", "–", ""
        if first:
            folder, name = os.path.split(os.path.normpath(first.full_path))
            key = (first.full_path, first.mtime)
            if key not in self._date_cache:        # reading EXIF costs time
                date = dates.capture_date(first.full_path)
                self._date_cache[key] = (
                    dates.format_date(date),
                    date.isoformat() if hasattr(date, "isoformat")
                    else str(date or ""))
            created, stamp = self._date_cache[key]
        row = (g["id"], g["category"], name, len(members),
               g["original_file_id"], g["decision"], created, folder)
        keys = (g["id"], g["category"], name.casefold(), folder.casefold(),
                stamp, len(members),
                marks.group_status(self.ctx.repos, g["id"], g["decision"],
                                   job_ids))
        return row, keys

    def _status(self, row: tuple) -> str:
        return marks.group_status(self.ctx.repos, row[0], row[5], self._job_ids)

    def _sort_by(self, column: int) -> None:
        descending = self._sort == (column, False)     # second click reverses
        self._sort = (column, descending)
        header = self.table.view.horizontalHeader()
        header.setSortIndicatorShown(True)
        header.setSortIndicator(
            column, Qt.DescendingOrder if descending else Qt.AscendingOrder)
        self.table.model.page = 0
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.table.reload()
        finally:
            QApplication.restoreOverrideCursor()
        self._clear_members()

    def _show_folder(self, visible: bool) -> None:
        self.btn_folder.setText(tr("Ordner ▾") if visible else tr("Ordner ▸"))
        self.table.view.setColumnHidden(FOLDER_COLUMN, not visible)
        if visible:
            self.table.view.setColumnWidth(FOLDER_COLUMN, 260)

    def refresh(self) -> None:
        # never act on ticked groups that the filters hide
        if self.table.model.checked:
            self.table.model.set_checked(
                self.table.model.checked & self._matching_ids())
        self.categories.refresh()
        self.table.reload()
        self._clear_members()

    def _kind_changed(self) -> None:
        self.table.model.page = 0
        self.refresh()

    def _select_category(self, code: str) -> None:
        self.cmb_cat.setCurrentIndex(
            self.cmb_cat.findText(f"{code} · {title(code)}"))

    def _remove_marked(self) -> None:
        if remove_marked(self.ctx, self):
            self.refresh()

    def _organize(self) -> None:
        OrganizeDialog(self.ctx, self).exec()
        self.refresh()

    def _clear_members(self) -> None:
        self.tbl_members.setRowCount(0)
        self.preview.clear()
        self.lbl_ai.setText("")

    def _group_id(self) -> int | None:
        row = self.table.selected_row()
        return row[0] if row else None

    def _show_group(self, _row) -> None:
        gid = self._group_id()
        if gid is None:
            return
        r = self.ctx.repos
        g = r.groups.get(gid)
        self.tbl_members.setRowCount(0)
        members = r.groups.members(gid, self.ctx.scan_filter())
        self.preview.show_files(members, g["original_file_id"] if g else None)
        broken = defects.ids(r)
        for mf in members:
            row = self.tbl_members.rowCount()
            self.tbl_members.insertRow(row)
            role = "Original" if g and g["original_file_id"] == mf.id else ""
            changed = datetime.fromtimestamp(mf.mtime).strftime(
                "%d.%m.%Y %H:%M") if mf.mtime else ""
            folder, name = os.path.split(os.path.normpath(mf.full_path))
            cells = [str(mf.id), name,
                     dates.format_date(dates.capture_date(mf.full_path)),
                     changed, f"{mf.size:,}".replace(",", "."), role, folder]
            for col, val in enumerate(cells):
                item = QTableWidgetItem(val)
                if mf.id in broken:
                    item.setBackground(QColor(defects.RED))
                    item.setForeground(QColor(defects.ON_RED))
                    item.setToolTip(tr("Als defekt markiert"))
                self.tbl_members.setItem(row, col, item)
        self.lbl_ai.setText(g["ai_rationale"] if g and g["ai_rationale"] else "")
        self.tbl_members.resizeColumnsToContents()
        # Auswahl auf erste Zeile
        if self.tbl_members.rowCount():
            self.tbl_members.selectRow(0)

    def _selected_file_id(self) -> int | None:
        cur = self.tbl_members.currentRow()
        if cur < 0:
            return None
        item = self.tbl_members.item(cur, 0)
        return int(item.text()) if item else None

    # ------------------------------------------------------------------ Aktionen
    def _suggest_original(self) -> None:
        gid = self._group_id()
        if gid is None:
            return
        from app.duplicates.scoring import select_original  # lazy (Agent 1)
        members = self.ctx.repos.groups.members(gid, self.ctx.scan_filter())
        src_by_id = {s.id: s for s in self.ctx.repos.sources.list_all()}
        best = select_original(members, src_by_id)
        self.ctx.repos.groups.set_original(gid, best)
        self.table.reload()
        self._show_group(None)

    def _accept(self) -> None:
        gid = self._group_id()
        if gid is None:
            return
        g = self.ctx.repos.groups.get(gid)
        if not g or not g["original_file_id"]:
            QMessageBox.information(self, tr("Dubletten"),
                                    tr("Erst Original vorschlagen."))
            return
        self.ctx.repos.groups.set_decision(gid, DecisionKind.KEEP_ORIGINAL.value)
        for mf in self.ctx.repos.groups.members(gid, self.ctx.scan_filter()):
            if mf.id != g["original_file_id"]:
                self.ctx.repos.decisions.record(
                    gid, mf.id, DecisionKind.KEEP_ORIGINAL, g["original_file_id"])
        self.table.reload()

    def _ignore(self) -> None:
        gid = self._group_id()
        if gid is None:
            return
        self.ctx.repos.groups.set_decision(gid, DecisionKind.IGNORE.value)
        self.table.reload()

    def _ai_rate(self) -> None:
        gid = self._group_id()
        if gid is None:
            return
        ai_cfg = self.ctx.config.ai
        if not ai_cfg.get("enabled"):
            QMessageBox.information(self, "KI",
                                    tr("KI in den Einstellungen nicht aktiviert."))
            return
        from app.ai.client import AiClient  # lazy (Agent 2)
        client = AiClient(ai_cfg)
        members = self.ctx.repos.groups.members(gid, self.ctx.scan_filter())
        text = client.rate_group(members)
        self.ctx.repos.groups.set_ai_rationale(gid, text)
        self.lbl_ai.setText(text)

    def _open_viewer(self) -> None:
        fid = self._selected_file_id()
        if fid is not None:
            self.open_in_viewer.emit(fid)