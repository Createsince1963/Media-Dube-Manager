# -*- coding: utf-8 -*-
"""Quellen-Seite: CRUD bis 4 Quellen, Volume-Identität, Neu-Anbinden."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QMessageBox, QPushButton, QSpinBox,
    QVBoxLayout, QWidget,
)

from app.core.volumes import volume_info
from app.gui.app_context import AppContext
from app.gui.widgets.paged_table import PagedTable

MAX_SOURCES = 4


class SourcesPage(QWidget):
    scan_requested = Signal(int)   # source_id

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        lay = QVBoxLayout(self)

        self.table = PagedTable(
            self._fetch,
            [("ID", lambda r: str(r[0]), 50),
             ("Label", lambda r: r[1], 160),
             ("Wurzel", lambda r: r[2], 320),
             ("Serial", lambda r: str(r[3]), 110),
             ("Label (Vol)", lambda r: r[4], 110),
             ("Prio", lambda r: str(r[5]), 50),
             ("Aktiv", lambda r: "ja" if r[6] else "nein", 60)],
            page_size=10)
        lay.addWidget(self.table)

        btns = QHBoxLayout()
        self.btn_add = QPushButton("Quelle hinzufügen")
        self.btn_add.setObjectName("Primary")
        self.btn_remove = QPushButton("Entfernen")
        self.btn_toggle = QPushButton("Aktiv/Inaktiv")
        self.btn_relink = QPushButton("Neu verbinden (Buchstabe geändert)")
        self.btn_scan = QPushButton("Diese Quelle scannen")
        self.btn_scan.clicked.connect(self._scan_selected)
        btns.addWidget(self.btn_add)
        btns.addWidget(self.btn_remove)
        btns.addWidget(self.btn_toggle)
        btns.addWidget(self.btn_relink)
        btns.addStretch(1)
        btns.addWidget(self.btn_scan)
        lay.addLayout(btns)

        self.btn_add.clicked.connect(self._add)
        self.btn_remove.clicked.connect(self._remove)
        self.btn_toggle.clicked.connect(self._toggle)
        self.btn_relink.clicked.connect(self._relink)

    # ------------------------------------------------------------------ Daten
    def _fetch(self, offset: int, limit: int):
        srcs = self.ctx.repos.sources.list_all()
        total = len(srcs)
        rows = [(s.id, s.label, s.root_path, s.volume_serial, s.volume_label,
                 s.priority, s.active) for s in srcs[offset:offset + limit]]
        return rows, total

    def refresh(self) -> None:
        self.table.reload()

    def _selected(self):
        row = self.table.selected_row()
        return row[0] if row else None

    # ------------------------------------------------------------------ Aktionen
    def _add(self) -> None:
        n = len(self.ctx.repos.sources.list_all())
        if n >= MAX_SOURCES:
            QMessageBox.warning(self, "Quellen",
                                f"Maximal {MAX_SOURCES} Quellen (aktuell {n}).")
            return
        folder = QFileDialog.getExistingDirectory(self, "Quellverzeichnis wählen")
        if not folder:
            return
        vi = volume_info(folder)
        serial = vi.serial if vi else 0
        vlabel = vi.label if vi else ""
        src = self.ctx.repos.sources.add(
            label=folder.split("\\")[-1] or folder, root_path=folder,
            volume_serial=serial, volume_label=vlabel, priority=n + 1)
        self.ctx.repos.sources.set_active(src, True)
        self.refresh()

    def _remove(self) -> None:
        sid = self._selected()
        if sid is None:
            return
        # media_files.source_id … ON DELETE CASCADE + FK=ON → Quell-Löschung
        # reißt zugehörige Medien mit. Text muss das zeigen (Security S-4).
        n_media = self.ctx.repos.media.count(sid)
        if n_media:
            text = (f"Quelle #{sid} entfernen?\n"
                    f"{n_media:,} zugehörige Medien werden aus der DB "
                    f"entfernt (FK CASCADE).".replace(",", "."))
        else:
            text = f"Quelle #{sid} entfernen? (Medien bleiben in DB)"
        if QMessageBox.question(self, "Quelle entfernen", text) \
                == QMessageBox.Yes:
            self.ctx.repos.sources.delete(sid)
            self.refresh()

    def _toggle(self) -> None:
        sid = self._selected()
        if sid is None:
            return
        src = self.ctx.repos.sources.get(sid)
        if src:
            self.ctx.repos.sources.set_active(sid, not src.active)
            self.refresh()

    def _relink(self) -> None:
        """Laufwerksbuchstabe geändert: neuen Buchstaben wählen, Identität prüfen."""
        sid = self._selected()
        if sid is None:
            return
        src = self.ctx.repos.sources.get(sid)
        if not src:
            return
        folder = QFileDialog.getExistingDirectory(
            self, f"Neuer Pfad für Quelle '{src.label}'", src.root_path)
        if not folder:
            return
        vi = volume_info(folder)
        if vi and src.volume_serial and not (vi.serial == src.volume_serial):
            QMessageBox.warning(
                self, "Neu verbinden",
                f"Volume-Serial weicht ab ({src.volume_serial} ≠ {vi.serial}). "
                "Anderes Laufwerk?")
        self.ctx.repos.sources.set_root(
            sid, folder, vi.serial if vi else src.volume_serial,
            vi.label if vi else src.volume_label)
        self.refresh()

    def _scan_selected(self) -> None:
        sid = self._selected()
        if sid is not None:
            self.scan_requested.emit(sid)