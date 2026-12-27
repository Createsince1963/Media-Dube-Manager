# -*- coding: utf-8 -*-
"""Categories A-E as readable text with group and file counts."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from app.core.categories import CATEGORY_INFO
from app.gui.app_context import AppContext
from app.organize.scans import scan_clause
from app.core.i18n import tr


def category_counts(repos, job_ids: set | None = None
                    ) -> dict[str, tuple[int, int]]:
    """category -> (groups, files)"""
    where, args = "", []
    if job_ids is not None:
        clause, args = scan_clause(job_ids, "s.")
        where = f" AND {clause.replace('s.', 'm.')}"
    rows = repos.groups.con.execute(
        "SELECT category, COUNT(*), SUM(files) FROM (SELECT g.id, g.category,"
        " COUNT(*) files FROM duplicate_groups g JOIN duplicate_members d"
        " ON d.group_id=g.id JOIN media_files m ON m.id=d.file_id"
        f" AND m.status<>'removed'{where} GROUP BY g.id HAVING files>1)"
        " GROUP BY category", args).fetchall()
    return {r[0]: (r[1], r[2]) for r in rows}


class CategoryBar(QWidget):
    selected = Signal(str)   # category code

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.buttons: dict[str, QPushButton] = {}
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        for code, (_title, text) in CATEGORY_INFO.items():
            card = QFrame()
            card.setObjectName("Card")
            box = QVBoxLayout(card)
            button = QPushButton()
            button.clicked.connect(lambda _c=False, k=code: self.selected.emit(k))
            label = QLabel(tr(text))
            label.setObjectName("Dim")
            label.setWordWrap(True)
            box.addWidget(button)
            box.addWidget(label)
            box.addStretch(1)
            lay.addWidget(card, 1)
            self.buttons[code] = button

    def refresh(self) -> None:
        counts = category_counts(self.ctx.repos, self.ctx.scan_filter())
        for code, button in self.buttons.items():
            groups, files = counts.get(code, (0, 0))
            button.setText(tr('{} · {}\n{} Gruppen · {} Dateien').format(code, tr(CATEGORY_INFO[code][0]), groups, files))
