# -*- coding: utf-8 -*-
"""GUI-Smoke: MainWindow baut alle 8 Seiten, Navigation, Theme-Toggle,
Signal-Verdrahtung (Dashboard→Scans, Dubletten→Viewer). Skip, falls
PySide6 fehlt."""
from __future__ import annotations

import pytest

pytest.importorskip("PySide6.QtWidgets", reason="PySide6 nicht installiert")

from PySide6.QtWidgets import QApplication  # noqa: E402

from app.gui.app_context import AppContext  # noqa: E402
from app.gui.main_window import MainWindow  # noqa: E402


@pytest.fixture()
def win(paths) -> MainWindow:
    app = QApplication.instance() or QApplication([])
    ctx = AppContext(paths=paths)
    w = MainWindow(ctx)
    yield w
    w.close()


def test_all_pages(win):
    assert win.stack.count() == 9
    names = [type(w).__name__ for w in
             (win.stack.widget(i) for i in range(win.stack.count()))]
    assert names == ["DashboardPage", "SourcesPage", "ScansPage",
                     "DuplicatesPage", "ViewerPage", "DecisionsPage",
                     "HistoryPage", "SettingsPage", "LogsPage"]


def test_nav_goto(win, qapp):
    win.goto("Dubletten")
    assert isinstance(win.current_page(), __import__(
        "app.gui.pages.duplicates_page", fromlist=["DuplicatesPage"]
    ).DuplicatesPage)
    win.goto("Protokolle")
    assert isinstance(win.current_page(), __import__(
        "app.gui.pages.logs_page", fromlist=["LogsPage"]
    ).LogsPage)
    qapp.processEvents()


def test_refresh_all_pages(win, qapp):
    for i in range(win.stack.count()):
        win.stack.setCurrentIndex(i)
        p = win.stack.widget(i)
        if hasattr(p, "refresh"):
            p.refresh()
        qapp.processEvents()


def test_theme_toggle(win, qapp):
    before = win.ctx.dark
    win._toggle_theme()
    assert win.ctx.dark != before
    win._toggle_theme()
    assert win.ctx.dark == before
    qapp.processEvents()


def test_dashboard_signals_wired(win):
    assert win.page_dashboard.goto_scans is not None
    assert win.page_dashboard.goto_sources is not None
    assert win.page_dashboard.goto_duplicates is not None
    assert win.page_sources.scan_requested is not None
    assert win.page_duplicates.open_in_viewer is not None


def test_open_in_viewer_routes(win, qapp):
    # Dubletten-Seite sendet open_in_viewer(file_id) → Viewer zeigt Datei
    win.page_duplicates.open_in_viewer.emit(999)
    qapp.processEvents()
    # Viewer ohne DB-Eintrag: Panel bleibt leer, kein Crash
    assert isinstance(win.current_page(), win.page_viewer.__class__)