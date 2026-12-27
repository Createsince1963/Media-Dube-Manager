# -*- coding: utf-8 -*-
"""Entscheidungen-Seite: Historie aller user_decisions (gepaggt)."""
from __future__ import annotations

from PySide6.QtWidgets import QVBoxLayout, QWidget

from app.gui.app_context import AppContext
from app.gui.widgets.paged_table import PagedTable


class DecisionsPage(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        lay = QVBoxLayout(self)
        self.table = PagedTable(
            self._fetch,
            [("ID", lambda r: str(r[0]), 55),
             ("Gruppe", lambda r: str(r[1]), 65),
             ("Datei", lambda r: str(r[2]), 65),
             ("Art", lambda r: r[3], 110),
             ("Original", lambda r: str(r[4] or "—"), 70),
             ("Notiz", lambda r: r[5], 200),
             ("Zeit", lambda r: r[6], 140)],
            page_size=100)
        lay.addWidget(self.table)

    def _fetch(self, offset: int, limit: int):
        rows_r, total = self.ctx.repos.decisions.list_paged(offset, limit)
        out = [(d["id"], d["group_id"], d["file_id"], d["kind"],
                d["original_file_id"], d["note"], d["created_at"])
               for d in rows_r]
        return out, total

    def refresh(self) -> None:
        self.table.reload()