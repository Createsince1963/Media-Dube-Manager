# -*- coding: utf-8 -*-
"""Dubletten-Seite: Gruppenliste (Kategorie-Filter), Mitglieder,
Original-Vorschlag, Entscheidungen, optionale KI-Bewertung."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox, QGroupBox, QHBoxLayout, QLabel, QMessageBox, QPushButton,
    QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from app.core.models import DecisionKind, DuplicateCategory
from app.gui.app_context import AppContext
from app.gui.widgets.paged_table import PagedTable


class DuplicatesPage(QWidget):
    open_in_viewer = Signal(int)   # file_id

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        lay = QVBoxLayout(self)

        # Filter
        top = QHBoxLayout()
        top.addWidget(QLabel("Kategorie:"))
        self.cmb_cat = QComboBox()
        self.cmb_cat.addItem("Alle", None)
        for cat in DuplicateCategory:
            self.cmb_cat.addItem(cat.value, cat)
        top.addWidget(self.cmb_cat)
        self.chk_pending = QComboBox()
        self.chk_pending.addItem("Alle Gruppen", False)
        self.chk_pending.addItem("Nur ohne Entscheidung", True)
        top.addWidget(self.chk_pending)
        top.addStretch(1)
        self.btn_refresh = QPushButton("Aktualisieren")
        top.addWidget(self.btn_refresh)
        lay.addLayout(top)

        split = QSplitter(Qt.Horizontal)
        lay.addWidget(split, 1)

        # Gruppen
        self.table = PagedTable(
            self._fetch,
            [("ID", lambda r: str(r[0]), 55),
             ("Kat.", lambda r: r[1], 45),
             ("Fingerprint", lambda r: r[2][:18] + "…" if len(r[2]) > 18 else r[2], 150),
             ("Mitglieder", lambda r: str(r[3]), 80),
             ("Original", lambda r: str(r[4] or "—"), 70),
             ("Entsch.", lambda r: r[5] or "offen", 100)],
            page_size=100)
        split.addWidget(self.table)

        # Rechte Seite: Mitglieder + Aktionen
        right = QWidget()
        rl = QVBoxLayout(right)
        box = QGroupBox("Mitglieder der Gruppe")
        ml = QVBoxLayout(box)
        self.tbl_members = QTableWidget(0, 5)
        self.tbl_members.setHorizontalHeaderLabels(
            ["ID", "Pfad", "Größe", "Änderungszeit", "Rolle"])
        self.tbl_members.horizontalHeader().setStretchLastSection(True)
        self.tbl_members.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tbl_members.setSelectionBehavior(QTableWidget.SelectRows)
        ml.addWidget(self.tbl_members)
        rl.addWidget(box, 1)

        acts = QHBoxLayout()
        self.btn_suggest = QPushButton("Original vorschlagen")
        self.btn_suggest.setObjectName("Primary")
        self.btn_accept = QPushButton("Vorschlag bestätigen")
        self.btn_ignore = QPushButton("Gruppe ignorieren")
        self.btn_ai = QPushButton("KI bewerten")
        self.btn_open = QPushButton("Im Viewer öffnen")
        acts.addWidget(self.btn_suggest)
        acts.addWidget(self.btn_accept)
        acts.addWidget(self.btn_ignore)
        acts.addWidget(self.btn_ai)
        acts.addWidget(self.btn_open)
        rl.addLayout(acts)
        self.lbl_ai = QLabel("")
        self.lbl_ai.setWordWrap(True)
        rl.addWidget(self.lbl_ai)
        split.addWidget(right)
        split.setSizes([620, 560])

        self.table.rowActivated.connect(self._show_group)
        self.table.model.pageChanged.connect(lambda *_: self._clear_members())
        self.btn_suggest.clicked.connect(self._suggest_original)
        self.btn_accept.clicked.connect(self._accept)
        self.btn_ignore.clicked.connect(self._ignore)
        self.btn_ai.clicked.connect(self._ai_rate)
        self.btn_open.clicked.connect(self._open_viewer)
        self.btn_refresh.clicked.connect(self.refresh)
        self.cmb_cat.currentIndexChanged.connect(self.refresh)
        self.chk_pending.currentIndexChanged.connect(self.refresh)

    # ------------------------------------------------------------------ Daten
    def _fetch(self, offset: int, limit: int):
        cat = self.cmb_cat.currentData() if hasattr(self.cmb_cat, "currentData") else None
        only_pending = bool(self.chk_pending.currentData())
        rows, total = self.ctx.repos.groups.list_paged(offset, limit, cat, only_pending)
        out = []
        for g in rows:
            members = self.ctx.repos.groups.file_ids(g["id"])
            out.append((g["id"], g["category"], g["fingerprint"], len(members),
                        g["original_file_id"], g["decision"]))
        return out, total

    def refresh(self) -> None:
        self.table.reload()

    def _clear_members(self) -> None:
        self.tbl_members.setRowCount(0)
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
        for mf in r.groups.members(gid):
            row = self.tbl_members.rowCount()
            self.tbl_members.insertRow(row)
            role = "Original" if g and g["original_file_id"] == mf.id else ""
            cells = [str(mf.id), mf.rel_path,
                     f"{mf.size:,}".replace(",", "."),
                     f"{mf.mtime:.0f}" if mf.mtime else "", role]
            for col, val in enumerate(cells):
                self.tbl_members.setItem(row, col, QTableWidgetItem(val))
        self.lbl_ai.setText(g["ai_rationale"] if g and g["ai_rationale"] else "")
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
        members = self.ctx.repos.groups.members(gid)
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
            QMessageBox.information(self, "Dubletten",
                                    "Erst Original vorschlagen.")
            return
        self.ctx.repos.groups.set_decision(gid, DecisionKind.KEEP_ORIGINAL.value)
        for mf in self.ctx.repos.groups.members(gid):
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
                                    "KI in den Einstellungen nicht aktiviert.")
            return
        from app.ai.client import AiClient  # lazy (Agent 2)
        client = AiClient(ai_cfg)
        members = self.ctx.repos.groups.members(gid)
        text = client.rate_group(members)
        self.ctx.repos.groups.set_ai_rationale(gid, text)
        self.lbl_ai.setText(text)

    def _open_viewer(self) -> None:
        fid = self._selected_file_id()
        if fid is not None:
            self.open_in_viewer.emit(fid)