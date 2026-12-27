# -*- coding: utf-8 -*-
"""Quellen-Seite: CRUD bis 20 Quellen, Ordner per Drag & Drop, Volume-Identität, Neu-Anbinden."""
from __future__ import annotations

import sqlite3

import os

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QMessageBox, QPushButton, QSpinBox,
    QVBoxLayout, QWidget,
)

from app.database.connection import backup_database
from app.gui.pages.history_page import scan_running
from app.core.volumes import volume_info
from app.gui.app_context import AppContext
from app.gui.widgets.drop_zone import DropZone
from app.gui.widgets.paged_table import PagedTable
from app.core.i18n import tr
from app.gui.widgets.tag_sources import offer_tag
from app.organize import tag_folder

MAX_SOURCES = 20


def _path_key(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def _dropped_folders(event) -> list[str]:
    return [url.toLocalFile() for url in event.mimeData().urls()
            if url.isLocalFile() and os.path.isdir(url.toLocalFile())]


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
             (tr("Wurzel"), lambda r: r[2], 320),
             ("Serial", lambda r: str(r[3]), 110),
             ("Label (Vol)", lambda r: r[4], 110),
             ("Prio", lambda r: str(r[5]), 50),
             (tr("Aktiv"), lambda r: tr("ja") if r[6] else tr("nein"), 60),
             (tr("Erfasst"), lambda r: tr("✓ {} Dateien").format(r[7]) if r[7] else "–", 130)],
            page_size=MAX_SOURCES)
        lay.addWidget(self.table)
        self.drop_zone = DropZone(self.table.view)
        self.setAcceptDrops(True)

        btns = QHBoxLayout()
        self.btn_add = QPushButton(tr("Quelle hinzufügen"))
        self.btn_add.setObjectName("Primary")
        self.btn_remove = QPushButton(tr("Entfernen"))
        self.btn_toggle = QPushButton(tr("Aktiv/Inaktiv"))
        self.btn_relink = QPushButton(tr("Neu verbinden (Buchstabe geändert)"))
        self.btn_scan = QPushButton(tr("Diese Quelle scannen"))
        self.btn_scan.clicked.connect(self._scan_selected)
        btns.addWidget(self.btn_add)
        btns.addWidget(self.btn_remove)
        btns.addWidget(self.btn_toggle)
        btns.addWidget(self.btn_relink)
        self.btn_reset = QPushButton(tr("Scan-Ergebnisse zurücksetzen …"))
        self.btn_reset.clicked.connect(self._reset_results)
        btns.addWidget(self.btn_reset)
        self.btn_tag = QPushButton(tr("DubScan_ setzen/entfernen"))
        self.btn_tag.clicked.connect(self._toggle_tag)
        btns.addWidget(self.btn_tag)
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
                 s.priority, s.active,
                 self.ctx.con.execute("SELECT COUNT(*) FROM media_files WHERE"
                                      " source_id=?", (s.id,)).fetchone()[0]) for s in srcs[offset:offset + limit]]
        return rows, total

    def refresh(self) -> None:
        self.table.reload()
        self.drop_zone.place()

    # ------------------------------------------------------------------ Drag & drop
    def dragEnterEvent(self, event) -> None:
        if _dropped_folders(event):
            event.acceptProposedAction()
            self.drop_zone.highlight(True)

    def dragLeaveEvent(self, event) -> None:
        self.drop_zone.highlight(False)

    def dropEvent(self, event) -> None:
        folders = _dropped_folders(event)
        self.drop_zone.highlight(False)
        if not folders:
            return
        event.acceptProposedAction()
        # Return to the file manager first; the message box would block it.
        QTimer.singleShot(0, lambda: self._add_folders(folders))

    def _toggle_tag(self) -> None:
        sid = self._selected()
        if sid is None:
            return
        if scan_running(self):
            QMessageBox.information(self, "Scan",
                                    tr("Bitte erst den laufenden Scan beenden."))
            return
        source = self.ctx.repos.sources.get(sid)
        if tag_folder.is_tagged(source.root_path):
            try:
                tag_folder.rename(self.ctx.repos, self.ctx.paths, sid, tag=False)
            except OSError as error:
                QMessageBox.warning(self, tr("Ordner kennzeichnen"), str(error))
        else:
            offer_tag(self, self.ctx, [source])
        self.refresh()

    def _selected(self):
        row = self.table.selected_row()
        return row[0] if row else None

    # ------------------------------------------------------------------ Aktionen
    def _add(self) -> None:
        n = len(self.ctx.repos.sources.list_all())
        if n >= MAX_SOURCES:
            QMessageBox.warning(self, tr("Quellen"),
                                tr('Maximal {} Quellen (aktuell {}).').format(MAX_SOURCES, n))
            return
        folder = QFileDialog.getExistingDirectory(self, tr("Quellverzeichnis wählen"))
        if folder:
            self._add_folders([folder])

    def _add_folders(self, folders: list[str]) -> None:
        sources = self.ctx.repos.sources.list_all()
        known = {_path_key(s.root_path) for s in sources}
        count = len(sources)
        duplicates, over_limit = [], []
        for folder in folders:
            if _path_key(folder) in known:
                duplicates.append(folder)
            elif count >= MAX_SOURCES:
                over_limit.append(folder)
            else:
                self._add_folder(folder, priority=count + 1)
                known.add(_path_key(folder))
                count += 1
        self.refresh()
        notes = []
        if duplicates:
            notes.append(tr("Bereits als Quelle vorhanden:") + "\n"
                         + "\n".join(duplicates))
        if over_limit:
            notes.append(tr('Maximal {} Quellen, nicht hinzugefügt:').format(MAX_SOURCES)
                         + "\n" + "\n".join(over_limit))
        if notes:
            QMessageBox.warning(self, tr("Quellen"), "\n\n".join(notes))

    def _add_folder(self, folder: str, priority: int) -> None:
        vi = volume_info(folder)
        src = self.ctx.repos.sources.add(
            label=os.path.basename(os.path.normpath(folder)) or folder, root_path=folder,
            volume_serial=vi.serial if vi else 0,
            volume_label=vi.label if vi else "", priority=priority)
        self.ctx.repos.sources.set_active(src, True)

    def _remove(self) -> None:
        sid = self._selected()
        if sid is None:
            return
        # media_files.source_id … ON DELETE CASCADE + FK=ON → Quell-Löschung
        # reißt zugehörige Medien mit. Text muss das zeigen (Security S-4).
        n_media = self.ctx.repos.media.count(sid)
        if n_media:
            text = (tr('Quelle #{} entfernen?\n{:,} zugehörige Medien werden aus der DB entfernt (FK CASCADE).').format(sid, n_media).replace(",", "."))
        else:
            text = tr('Quelle #{} entfernen? (Medien bleiben in DB)').format(sid)
        if QMessageBox.question(self, "Quelle entfernen", text) \
                == QMessageBox.Yes:
            self.ctx.repos.sources.delete(sid)
            self.refresh()

    def _reset_results(self) -> None:
        if scan_running(self):
            QMessageBox.information(self, tr("Zurücksetzen"),
                                    tr("Bitte erst den laufenden Scan beenden."))
            return
        sid = self._selected()
        box = QMessageBox(QMessageBox.Warning, tr("Scan-Ergebnisse zurücksetzen"),
                          tr("Dateiliste, Hashes, Gruppen, Markierungen und "
                          "Entscheidungen werden aus der Datenbank entfernt.\n"
                          "Deine Dateien und der Verlauf bleiben erhalten. "
                          "Vorher wird die Datenbank gesichert."), parent=self)
        one = None
        if sid is not None:
            one = box.addButton(tr('Nur Quelle #{}').format(sid), QMessageBox.AcceptRole)
        every = box.addButton(tr("Alle Quellen"), QMessageBox.DestructiveRole)
        cancel = box.addButton(tr("Abbrechen"), QMessageBox.RejectRole)
        box.setDefaultButton(cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked is not every and (one is None or clicked is not one):
            return
        try:
            backup = backup_database(
                self.ctx.con, os.path.join(self.ctx.paths.data_dir, "backup"))
        except (OSError, sqlite3.Error) as error:
            QMessageBox.warning(self, tr("Zurücksetzen"),
                                tr('Sicherung fehlgeschlagen, nichts geändert:\n{}').format(error))
            return
        count = self.ctx.repos.sources.reset_results(
            None if clicked is every else sid)
        self.refresh()
        QMessageBox.information(
            self, tr("Zurücksetzen"),
            tr('{} Einträge entfernt.\nSicherung: {}').format(count, backup))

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
            self, tr("Neuer Pfad für Quelle '{}'").format(src.label), src.root_path)
        if not folder:
            return
        vi = volume_info(folder)
        if vi and src.volume_serial and not (vi.serial == src.volume_serial):
            QMessageBox.warning(
                self, tr("Neu verbinden"),
                tr('Volume-Serial weicht ab ({} ≠ {}). Anderes Laufwerk?').format(src.volume_serial, vi.serial))
        self.ctx.repos.sources.set_root(
            sid, folder, vi.serial if vi else src.volume_serial,
            vi.label if vi else src.volume_label)
        self.refresh()

    def _scan_selected(self) -> None:
        sid = self._selected()
        if sid is not None:
            self.scan_requested.emit(sid)