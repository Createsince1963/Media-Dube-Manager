# -*- coding: utf-8 -*-
"""MainWindow: linke Symbolleiste (8 Seiten), QStackedWidget, Statusleiste.

Navigation per QToolButton (Standard-Icons, keine Assets); Seiten empfangen
den AppContext. Verdrahtung der Worker-Signale läuft hier.
"""
from __future__ import annotations

import logging

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QMainWindow, QSizePolicy,
    QStackedWidget, QStyle, QToolButton, QVBoxLayout, QWidget,
)

from app.gui.app_context import AppContext
from app.gui.pages.dashboard_page import DashboardPage
from app.gui.pages.sources_page import SourcesPage
from app.gui.pages.scans_page import ScansPage
from app.gui.pages.duplicates_page import DuplicatesPage
from app.gui.pages.viewer_page import ViewerPage
from app.gui.pages.decisions_page import DecisionsPage
from app.gui.pages.settings_page import SettingsPage
from app.gui.pages.logs_page import LogsPage

log = logging.getLogger("gui.main")


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle(
            f"Media Duplicate Manager — v{ctx.paths.version()}")
        self.resize(1440, 900)

        # ---- Seiten anlegen
        self.stack = QStackedWidget()
        self.page_dashboard = DashboardPage(ctx)
        self.page_sources = SourcesPage(ctx)
        self.page_scans = ScansPage(ctx)
        self.page_duplicates = DuplicatesPage(ctx)
        self.page_viewer = ViewerPage(ctx)
        self.page_decisions = DecisionsPage(ctx)
        self.page_settings = SettingsPage(ctx)
        self.page_logs = LogsPage(ctx)
        for p in (self.page_dashboard, self.page_sources, self.page_scans,
                  self.page_duplicates, self.page_viewer, self.page_decisions,
                  self.page_settings, self.page_logs):
            self.stack.addWidget(p)

        # ---- Linke Leiste
        side = QWidget()
        side.setObjectName("SideBar")
        side_lay = QVBoxLayout(side)
        side_lay.setContentsMargins(6, 10, 6, 10)
        side_lay.setSpacing(6)
        self.nav_buttons: list[QToolButton] = []
        style = self.style()
        titles = ("Dashboard", "Quellen", "Scans", "Dubletten", "Viewer",
                  "Entscheidungen", "Einstellungen", "Protokolle")
        icons = (QStyle.StandardPixmap.SP_DesktopIcon,
                 QStyle.StandardPixmap.SP_DriveHDIcon,
                 QStyle.StandardPixmap.SP_MediaPlay,
                 QStyle.StandardPixmap.SP_FileDialogListView,
                 QStyle.StandardPixmap.SP_FileIcon,
                 QStyle.StandardPixmap.SP_FileDialogContentsView,
                 QStyle.StandardPixmap.SP_ComputerIcon,
                 QStyle.StandardPixmap.SP_FileDialogDetailedView)
        for title, icon in zip(titles, icons):
            btn = QToolButton()
            btn.setObjectName("NavBtn")
            btn.setIcon(style.standardIcon(icon))
            btn.setIconSize(QSize(22, 22))
            btn.setToolTip(title)
            btn.setCheckable(True)
            btn.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            btn.clicked.connect(
                lambda _c=False, t=title: self.goto(t))
            side_lay.addWidget(btn, 0, Qt.AlignHCenter)
            self.nav_buttons.append(btn)
        side_lay.addStretch(1)
        # Dark-Toggle unten
        self.btn_theme = QToolButton()
        self.btn_theme.setObjectName("NavBtn")
        self.btn_theme.setText("☾")
        self.btn_theme.setToolTip("Theme umschalten")
        self.btn_theme.clicked.connect(self._toggle_theme)
        side_lay.addWidget(self.btn_theme, 0, Qt.AlignHCenter)

        central = QWidget()
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        row = QWidget()
        # horizontale Anordnung: side | stack
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        rl.addWidget(side, 0)
        rl.addWidget(self.stack, 1)
        cl.addWidget(row)
        self.setCentralWidget(central)

        # ---- Statusleiste
        self.lbl_status = QLabel("Bereit")
        self.statusBar().addPermanentWidget(self.lbl_status)

        # ---- Verdrahtung
        self.page_dashboard.goto_scans.connect(lambda: self.goto("Scans"))
        self.page_dashboard.goto_sources.connect(lambda: self.goto("Quellen"))
        self.page_dashboard.goto_duplicates.connect(lambda: self.goto("Dubletten"))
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
            if btn.toolTip() == title:
                btn.setChecked(True)
                self.stack.setCurrentIndex(i)
                page = self.stack.currentWidget()
                if hasattr(page, "refresh"):
                    page.refresh()
                break

    def current_page(self) -> QWidget:
        return self.stack.currentWidget()

    # ------------------------------------------------------------------ Theme
    def _toggle_theme(self) -> None:
        self._apply_theme(not self.ctx.dark)

    def _apply_theme(self, dark: bool) -> None:
        from PySide6.QtWidgets import QApplication
        from app.gui.theme import apply_theme
        self.ctx.dark = dark
        self.btn_theme.setText("☀" if dark else "☾")
        apply_theme(QApplication.instance(), dark)
        self.ctx.save_config()

    def status(self, text: str) -> None:
        self.lbl_status.setText(text)