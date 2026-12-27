# -*- coding: utf-8 -*-
"""AppContext — bündelt Paths, Config, DB, Repositories für die GUI.

Wird von app/main.py erzeugt und von jeder Seite übergeben.
"""
from __future__ import annotations

import sqlite3

from app.core.config import AppConfig
from app.core.paths import ApplicationPaths
from app.database.connection import connect
from app.database.repositories import Repositories


class AppContext:
    def __init__(self, paths: ApplicationPaths | None = None) -> None:
        self.paths = paths or ApplicationPaths.auto()
        self.paths.ensure_dirs()
        self.config = AppConfig.load(self.paths.app_config)
        self.con: sqlite3.Connection = connect(
            self.paths.db_path,
            busy_timeout_ms=int(self.config.get("db_busy_timeout_ms", 5000)))
        self.repos = Repositories(self.con)
        self.dark = self.repos.settings.get("theme", self.config.get("theme", "light")) == "dark"

    # Komfort
    @property
    def ffmpeg_ok(self) -> bool:
        return self.config.ffmpeg_ok

    def save_config(self) -> None:
        self.config.save()
        self.repos.settings.set("theme", "dark" if self.dark else "light")

    def close(self) -> None:
        try:
            self.con.close()
        except sqlite3.Error:
            pass