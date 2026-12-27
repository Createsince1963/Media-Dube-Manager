# -*- coding: utf-8 -*-
"""Zentrale Pfadauflösung — keine absoluten Pfade im übrigen Code.

Alle Pfade werden aus dem Projektstamm abgeleitet (Parent des app-Pakets).
Umschreibbar für Tests (tmp-Projekt) über ApplicationPaths(base=...).
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass


def _find_project_root(start: str | None = None) -> str:
    """Projektstamm = Verzeichnis, das 'app/' und 'VERSION' enthält."""
    cur = os.path.abspath(start or os.path.dirname(os.path.dirname(os.path.dirname(__file__))))
    while True:
        if os.path.isdir(os.path.join(cur, "app")) and os.path.isfile(os.path.join(cur, "VERSION")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            raise RuntimeError(f"Kein Projektstamm gefunden ab {cur}")
        cur = parent


@dataclass(frozen=True)
class ApplicationPaths:
    base: str

    @classmethod
    def auto(cls) -> "ApplicationPaths":
        if getattr(sys, "frozen", False):     # exe: user data lies next to it
            return cls(base=os.path.dirname(os.path.abspath(sys.executable)))
        return cls(base=_find_project_root())

    # Verzeichnisse
    @property
    def root(self) -> str:
        return self.base

    @property
    def resource_dir(self) -> str:
        """Read-only files shipped with the app (help, VERSION)."""
        return getattr(sys, "_MEIPASS", self.base) if getattr(sys, "frozen", False) else self.base

    @property
    def config_dir(self) -> str:
        return os.path.join(self.base, "config")

    @property
    def data_dir(self) -> str:
        return os.path.join(self.base, "data")

    @property
    def cache_dir(self) -> str:
        return os.path.join(self.base, "cache")

    @property
    def thumb_dir(self) -> str:
        return os.path.join(self.cache_dir, "thumbnails")

    @property
    def video_preview_dir(self) -> str:
        return os.path.join(self.cache_dir, "video_previews")

    @property
    def log_dir(self) -> str:
        return os.path.join(self.base, "logs")

    @property
    def docs_dir(self) -> str:
        return os.path.join(self.resource_dir, "docs")

    @property
    def scripts_dir(self) -> str:
        return os.path.join(self.base, "scripts")

    # Einzelne Dateien
    @property
    def app_config(self) -> str:
        return os.path.join(self.config_dir, "app.json")

    @property
    def db_path(self) -> str:
        return os.path.join(self.data_dir, "app.db")

    @property
    def db_backup(self) -> str:
        return os.path.join(self.data_dir, "app.db.bak")

    @property
    def log_file(self) -> str:
        return os.path.join(self.log_dir, "app.log")

    @property
    def version_file(self) -> str:
        return os.path.join(self.resource_dir, "VERSION")

    def ensure_dirs(self) -> None:
        for d in (self.config_dir, self.data_dir, self.thumb_dir,
                  self.video_preview_dir, self.log_dir):
            os.makedirs(d, exist_ok=True)

    def version(self) -> str:
        try:
            with open(self.version_file, encoding="utf-8") as f:
                return f.read().strip()
        except OSError:
            return "0.0.0"

    def thumb_path(self, cache_key: str) -> str:
        """Cache-Key = sha256-Präfix der Datei; 2 Ordner-Ebenen + 256px-JPEG."""
        a, b = cache_key[:2], cache_key[2:4]
        return os.path.join(self.thumb_dir, a, b, f"{cache_key}.jpg")

    def video_preview_path(self, cache_key: str, idx: int) -> str:
        a, b = cache_key[:2], cache_key[2:4]
        return os.path.join(self.video_preview_dir, a, b, f"{cache_key}_{idx:02d}.jpg")