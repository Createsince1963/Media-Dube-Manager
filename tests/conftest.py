# -*- coding: utf-8 -*-
"""Pytest-Konfiguration: pytest_env (lokal installiert) + Projektstamm im Path,
Offscreen-Qt für GUI-Tests, gemeinsame Fixtures (tmp-DB, Repos, Testpfade)."""
from __future__ import annotations

import os
import sys

import pytest

_TESTS = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_TESTS)

sys.path.insert(0, os.path.join(_TESTS, "pytest_env"))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.core.paths import ApplicationPaths  # noqa: E402
from app.core.config import AppConfig  # noqa: E402
from app.database.connection import connect  # noqa: E402
from app.database.repositories import Repositories  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def qapp():
    """QApplication (offscreen) für QPixmap/QImage-Tests — sonst Segfault
    bei Qt-Geraete-Funktionen ohne QGuiApplication."""
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        yield None
        return
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture()
def paths(tmp_path) -> ApplicationPaths:
    """Tmp-Projektstamm mit allen Verzeichnissen."""
    p = ApplicationPaths(base=str(tmp_path))
    p.ensure_dirs()
    return p


@pytest.fixture()
def config(paths) -> AppConfig:
    return AppConfig.load(paths.app_config)


@pytest.fixture()
def con(tmp_path):
    """Frische SQLite-Verbindung (tmp) + Migrationen."""
    c = connect(os.path.join(str(tmp_path), "app.db"))
    yield c
    c.close()


@pytest.fixture()
def repos(con) -> Repositories:
    return Repositories(con)


@pytest.fixture()
def ffmpeg_dir() -> str:
    """FFmpeg-Binärverzeichnis (leer, wenn nicht gefunden)."""
    from app.core.config import _find_ffmpeg
    return _find_ffmpeg()