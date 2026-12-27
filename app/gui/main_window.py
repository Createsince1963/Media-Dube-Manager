# -*- coding: utf-8 -*-
"""MainWindow: header with tab navigation (9 pages), QStackedWidget, status bar.

Navigation per QToolButton (Text, keine Assets); Seiten empfangen
den AppContext. Verdrahtung der Worker-Signale läuft hier.
"""
from __future__ import annotations

import glob
import logging
import os
import sqlite3
from datetime import datetime

from PySide6.QtCore import QByteArray, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QMainWindow, QMessageBox, QStackedWidget, QToolButton,
    QVBoxLayout, QWidget,
)

from app.gui.app_context import AppContext
from app.gui.widgets.scan_selector import ScanSelector
from app.gui.pages.dashboard_page import DashboardPage
from app.gui.pages.sources_page import SourcesPage
from app.gui.pages.scans_page import ScansPage
from app.gui.pages.duplicates_page import DuplicatesPage
from app.gui.pages.viewer_page import ViewerPage
from app.gui.pages.decisions_page import DecisionsPage
from app.gui.pages.history_page import HistoryPage
from app.gui.pages.settings_page import SettingsPage
from app.gui.pages.logs_page import LogsPage
from app.gui.license_dialog import LicenseDialog
from app.core.i18n import language, tr
from app.database.connection import backup_database
from app.gui.language import apply_language

log = logging.getLogger("gui.main")

SCAN_PAGES = ("Dashboard", "Dubletten", "Viewer", "Entscheidungen")


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle(
            f"Media Duplicate Manager — v{ctx.paths.version()}")
        self.resize(1440, 900)
        saved = ctx.repos.settings.get("window_geometry", "")
        if saved:
            self.restoreGeometry(QByteArray.fromBase64(saved.encode("ascii")))
        else:
            self.setWindowState(Qt.WindowMaximized)

        # ---- Seiten anlegen
        self.stack = QStackedWidget()
        self.page_dashboard = DashboardPage(ctx)
        self.page_sources = SourcesPage(ctx)
        self.page_scans = ScansPage(ctx)
        self.page_duplicates = DuplicatesPage(ctx)
        self.page_viewer = ViewerPage(ctx)
        self.page_decisions = DecisionsPage(ctx)
        self.page_history = HistoryPage(ctx)
        self.page_settings = SettingsPage(ctx)
        self.page_logs = LogsPage(ctx)
        for p in (self.page_dashboard, self.page_sources, self.page_scans,
                  self.page_duplicates, self.page_viewer, self.page_decisions,
                  self.page_history, self.page_settings, self.page_logs):
            self.stack.addWidget(p)

        # ---- Header: logo, navigation tabs, theme toggle
        logo = QLabel("MEDIA DUPES")
        logo.setObjectName("Logo")
        font = logo.font()
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 3)
        logo.setFont(font)
        sub = QLabel(tr("FINDEN · VERGLEICHEN · ENTSCHEIDEN"))
        sub.setObjectName("LogoSub")
        brand = QVBoxLayout()
        brand.setSpacing(0)
        brand.addWidget(logo)
        brand.addWidget(sub)

        head = QHBoxLayout()
        head.setSpacing(6)
        head.addLayout(brand)
        head.addStretch(1)
        self.nav_buttons: list[QToolButton] = []
        titles = ("Dashboard", tr("Quellen"), "Scans", tr("Dubletten"), "Viewer",
                  tr("Entscheidungen"), tr("Verlauf"), tr("Einstellungen"), tr("Protokolle"))
        pages = ("Dashboard", "Quellen", "Scans", "Dubletten", "Viewer",
                 "Entscheidungen", "Verlauf", "Einstellungen", "Protokolle")
        for page, title in zip(pages, titles):
            btn = QToolButton()
            btn.setObjectName("NavBtn")
            btn.setText(title)
            btn.setToolTip(title)
            btn.setProperty("page", page)
            btn.setCheckable(True)
            btn.setAutoExclusive(True)
            btn.clicked.connect(
                lambda _c=False, t=page: self.goto(t))
            head.addWidget(btn)
            self.nav_buttons.append(btn)
        self.btn_theme = QToolButton()
        self.btn_theme.setObjectName("NavBtn")
        self.btn_theme.setText("☾")
        self.btn_theme.setToolTip(tr("Theme umschalten"))
        self.btn_theme.clicked.connect(self._toggle_theme)
        head.addSpacing(8)
        head.addWidget(self.btn_theme)

        for text, tip, slot in (
                (tr("Hilfe"), tr("Hilfe öffnen (F1)"), self._open_help),
                (tr("Lizenzen"), tr("Lizenzen anzeigen"), self._open_licenses),
                (language().upper(), tr("Sprache wechseln: Deutsch / Englisch"),
                 self._toggle_language)):
            btn = QToolButton()
            btn.setObjectName("NavBtn")
            btn.setText(text)
            btn.setToolTip(tip)
            btn.clicked.connect(lambda _c=False, f=slot: f())
            head.addWidget(btn)
        QShortcut(QKeySequence.HelpContents, self, self._open_help)

        central = QWidget()
        central.setObjectName("Root")
        cl = QVBoxLayout(central)
        cl.setContentsMargins(14, 12, 14, 8)
        cl.setSpacing(8)
        cl.addLayout(head)
        self.scan_selector = ScanSelector(ctx)
        self.scan_selector.changed.connect(self._scans_changed)
        cl.addWidget(self.scan_selector)
        cl.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        # ---- Statusleiste
        self.lbl_status = QLabel(tr("Bereit"))
        self.statusBar().addPermanentWidget(self.lbl_status)

        # ---- Verdrahtung
        self.page_dashboard.goto_scans.connect(lambda: self.goto("Scans"))
        self.page_dashboard.goto_sources.connect(lambda: self.goto(tr("Quellen")))
        self.page_dashboard.goto_duplicates.connect(lambda: self.goto(tr("Dubletten")))
        self.page_sources.scan_requested.connect(self.page_scans.start_scan)
        self.page_duplicates.open_in_viewer.connect(
            lambda fid: (self.goto("Viewer"), self.page_viewer.open_file(fid)))
        self.page_settings.on_theme_changed = self._apply_theme

        self.goto("Dashboard")
        self._apply_theme(self.ctx.dark)
        log.info("MainWindow bereit (%d Seiten)", self.stack.count())

    # ------------------------------------------------------------------ Navigation
    def goto(self, title: str) -> None:
        for i, btn in enumerate(self.nav_buttons):
            if btn.property("page") == title:
                btn.setChecked(True)
                self.stack.setCurrentIndex(i)
                self.scan_selector.setVisible(title in SCAN_PAGES)
                self.scan_selector.refresh()
                page = self.stack.currentWidget()
                if hasattr(page, "refresh"):
                    page.refresh()
                break

    def _scans_changed(self) -> None:
        self.page_duplicates.table.model.page = 0
        self.page_decisions.table.model.page = 0
        self.page_viewer.dup_grid.page = 0
        self.current_page().refresh()

    def current_page(self) -> QWidget:
        return self.stack.currentWidget()

    # ------------------------------------------------------------------ Theme
    def _toggle_theme(self) -> None:
        self._apply_theme(not self.ctx.dark)

    def _apply_theme(self, dark: bool) -> None:
        from app.gui.theme import apply_theme
        self.ctx.dark = dark
        self.btn_theme.setText("☀" if dark else "☾")
        apply_theme(QApplication.instance(), dark)
        self.ctx.save_config()

    # ------------------------------------------------------------------ Help, language
    def _open_licenses(self) -> None:
        LicenseDialog(self.ctx, self).exec()

    def _open_help(self) -> None:
        name = "help.html" if language() == "en" else "help_de.html"
        path = os.path.join(self.ctx.paths.docs_dir, name)
        if not os.path.isfile(path) or not QDesktopServices.openUrl(
                QUrl.fromLocalFile(path)):
            QMessageBox.warning(self, tr("Hilfe"), tr("Nicht gefunden: {}").format(path))

    def _toggle_language(self) -> None:
        worker = self.page_scans.worker
        if worker is not None and worker.isRunning():
            QMessageBox.information(self, "Scan",
                                    tr("Bitte erst den laufenden Scan beenden."))
            return
        new = "en" if language() == "de" else "de"
        app = QApplication.instance()
        apply_language(app, new)
        self.ctx.config.set("language", new)
        self.ctx.save_config()
        self._save_geometry()
        window = MainWindow(self.ctx)
        app.mdm_window = window          # keep a reference
        window.show()
        self.hide()
        self.close()
        self.deleteLater()

    # ------------------------------------------------------------------ Exit
    def _save_geometry(self) -> None:
        self.ctx.repos.settings.set(
            "window_geometry",
            bytes(self.saveGeometry().toBase64()).decode("ascii"))

    def ask_backup(self) -> bool:
        """Offer a database backup before quitting. False: keep running."""
        if not self.ctx.con.execute("SELECT 1 FROM media_files LIMIT 1").fetchone():
            return True
        folder = os.path.join(self.ctx.paths.data_dir, "backup")
        saved = sorted(glob.glob(os.path.join(folder, "*.db")), key=os.path.getmtime)
        last = (datetime.fromtimestamp(os.path.getmtime(saved[-1]))
                .strftime("%d.%m.%Y %H:%M") if saved else tr("noch keine"))
        box = QMessageBox(QMessageBox.Question, tr("Beenden"), tr(
            "Scan-Datenbank vor dem Beenden sichern?\n\nLetzte Sicherung: {}"
            ).format(last), parent=self)
        save = box.addButton(tr("Sichern und beenden"), QMessageBox.AcceptRole)
        skip = box.addButton(tr("Ohne Sicherung beenden"), QMessageBox.DestructiveRole)
        cancel = box.addButton(tr("Abbrechen"), QMessageBox.RejectRole)
        box.setDefaultButton(save)
        box.setEscapeButton(cancel)
        box.exec()
        if box.clickedButton() is save:
            try:
                backup_database(self.ctx.con, folder)
            except (OSError, sqlite3.Error) as error:
                QMessageBox.warning(self, tr("Beenden"), tr(
                    "Sicherung fehlgeschlagen, nichts geändert:\n{}").format(error))
                return False
            return True
        return box.clickedButton() is skip

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt)
        # only when the user closes the window, not for close() from code
        if event.spontaneous() and not self.ask_backup():
            event.ignore()
            return
        self.page_scans.shutdown()
        self._save_geometry()
        super().closeEvent(event)

    def status(self, text: str) -> None:
        self.lbl_status.setText(text)