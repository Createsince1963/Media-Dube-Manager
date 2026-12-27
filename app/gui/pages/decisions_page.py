# -*- coding: utf-8 -*-
"""Entscheidungen-Seite: Historie aller user_decisions (gepaggt)."""
from __future__ import annotations

import os

from PySide6.QtWidgets import QVBoxLayout, QWidget

from app.core import resolution
from app.gui.app_context import AppContext
from app.gui.widgets.paged_table import PagedTable
from app.core.i18n import tr


def _name(media, file_id) -> str:
    if media:
        return os.path.basename(media.full_path)
    return str(file_id or "—")


class DecisionsPage(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        lay = QVBoxLayout(self)
        self.table = PagedTable(
            self._fetch,
            [("ID", lambda r: str(r[0]), 55),
             (tr("Gruppe"), lambda r: str(r[1]), 65),
             (tr("Datei"), lambda r: r[2], 260),
             (tr("Auflösung"), lambda r: r[3], 110),
             (tr("Art"), lambda r: r[4], 110),
             ("Original", lambda r: r[5], 260),
             (tr("Auflösung Original"), lambda r: r[6], 140),
             (tr("Notiz"), lambda r: r[7], 200),
             (tr("Zeit"), lambda r: r[8], 140)],
            page_size=100)
        lay.addWidget(self.table)

    def _fetch(self, offset: int, limit: int):
        rows_r, total = self.ctx.repos.decisions.list_paged(
            offset, limit, self.ctx.scan_filter())
        out = []
        for d in rows_r:
            media = self.ctx.repos.media.get(d["file_id"])
            original = (self.ctx.repos.media.get(d["original_file_id"])
                        if d["original_file_id"] else None)
            out.append((d["id"], d["group_id"], _name(media, d["file_id"]),
                        resolution.text(media), d["kind"],
                        _name(original, d["original_file_id"]),
                        resolution.text(original), d["note"], d["created_at"]))
        return out, total

    def refresh(self) -> None:
        self.table.reload()