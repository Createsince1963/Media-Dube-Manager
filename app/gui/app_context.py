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
from app.duplicates.scoring import select_original
from app.organize import scans


def refresh_originals(repos) -> int:
    """Choose the original again for groups without a decision or a mark."""
    rows = repos.con.execute(
        "SELECT id, original_file_id FROM duplicate_groups g WHERE decision IS NULL"
        " AND NOT EXISTS (SELECT 1 FROM duplicate_members d JOIN media_metadata x"
        " ON x.file_id=d.file_id AND x.key='mark' WHERE d.group_id=g.id)").fetchall()
    sources = {s.id: s for s in repos.sources.list_all()}
    changed = 0
    with repos.con:
        for gid, old in rows:
            members = [m for m in map(repos.media.get, repos.groups.file_ids(gid)) if m]
            best = select_original(members, sources)
            if best is None or best == old:
                continue
            repos.con.execute("UPDATE duplicate_groups SET original_file_id=?"
                              " WHERE id=?", (best, gid))
            repos.con.execute("UPDATE duplicate_members SET role=CASE WHEN file_id=?"
                              " THEN 'original' ELSE 'member' END WHERE group_id=?",
                              (best, gid))
            changed += 1
    return changed


class AppContext:
    def __init__(self, paths: ApplicationPaths | None = None) -> None:
        self.paths = paths or ApplicationPaths.auto()
        self.paths.ensure_dirs()
        self.config = AppConfig.load(self.paths.app_config)
        self.con: sqlite3.Connection = connect(
            self.paths.db_path,
            busy_timeout_ms=int(self.config.get("db_busy_timeout_ms", 5000)))
        self.repos = Repositories(self.con)
        # Scans chosen for the views; None = the current one. Not persisted.
        self.scan_choice: set | None = None
        if self.repos.settings.get("original_rule", "") != "2":
            refresh_originals(self.repos)
            self.repos.settings.set("original_rule", "2")
        # New design: switch existing installations to dark once.
        if self.repos.settings.get("design", "") != "2":
            self.repos.settings.set("theme", "dark")
            self.repos.settings.set("design", "2")
        self.dark = self.repos.settings.get("theme", self.config.get("theme", "dark")) == "dark"

    def scan_filter(self) -> set:
        """Job ids the views show (files of inactive sources never count)."""
        return scans.effective_ids(scans.list_scans(self.repos),
                                   self.scan_choice)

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