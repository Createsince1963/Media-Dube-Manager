# -*- coding: utf-8 -*-
"""AnalysisWorker — QThread for perceptual hashing and clustering.

Thin wrapper around ``phash.stage_bc`` (one group per motif).

Signals:
    progress(phase, done, total)
    summary(dict)
    failed(message)
"""
from __future__ import annotations

import threading
import time

from PySide6.QtCore import QThread, Signal

from app.core.config import AppConfig
from app.database.connection import connect
from app.database.repositories import Repositories
from app.duplicates.phash import stage_bc


class AnalysisWorker(QThread):
    progress = Signal(str, int, int)     # phase, done, total
    summary = Signal(dict)
    failed = Signal(str)

    def __init__(self, db_path: str, config: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self._db_path = db_path
        self._config = config
        self._cancel = threading.Event()
        # Signale aus dem Worker-Thread: Direct-Connect-Slot sammelt,
        # drain_signals() emittiert im Main-Thread erneut (s. ScanWorker).
        self._pending: list[tuple[str, tuple]] = []
        self._lock = threading.Lock()
        self.progress.connect(lambda *a: self._queue("progress", a))
        self.summary.connect(lambda *a: self._queue("summary", a))
        self.failed.connect(lambda *a: self._queue("failed", a))

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def cancel_requested(self) -> bool:
        return self._cancel.is_set()

    # ------------------------------------------------------------ Signale
    def _queue(self, name: str, args: tuple) -> None:
        with self._lock:
            self._pending.append((name, args))

    def drain_signals(self) -> None:
        """Gesammelte Signale im aktuellen (Main-)Thread erneut emittieren."""
        with self._lock:
            items, self._pending = self._pending, []
        for name, args in items:
            getattr(self, name).emit(*args)

    # ------------------------------------------------------------ Lauf
    def run(self) -> None:
        """Eigene Verbindung im Thread; einmal Wiederholung bei "database is
        locked" (zweiter Verbindungs-Halter, z. B. Test/GUI-Fixture)."""
        busy = int(self._config.get("db_busy_timeout_ms", 5000))
        con = connect(self._db_path, busy)
        try:
            for attempt in (1, 2):
                try:
                    self._run_body(con)
                    break
                except Exception as exc:    # noqa: BLE001
                    if "locked" in str(exc) and attempt == 1:
                        time.sleep(0.1)
                        self._cancel.clear()
                        continue
                    self.failed.emit(f"{type(exc).__name__}: {exc}")
                    break
        finally:
            con.close()

    def _run_body(self, con) -> None:
        repos = Repositories(con)
        repos.jobs.on_tick = self._on_tick
        total = len(repos.phash.unhashed_image_ids())
        self.progress.emit("phash", 0, total)
        try:
            stats = stage_bc(repos, self._config)
        except _Cancelled:
            stats = {}
        summary = {"hashed": stats.get("computed", 0), "total": total,
                   "errors": repos.errors.count_by_stage().get("phash", 0),
                   "groups": sum(stats.get(k, 0) for k in
                                 ("groups_b", "groups_c", "groups_e")),
                   "cancelled": self._cancel.is_set()}
        self.progress.emit("done", total, total)
        self.summary.emit(summary)

    def _on_tick(self, phase: str, done: int, total: int) -> None:
        if self._cancel.is_set():
            raise _Cancelled
        self.progress.emit(phase, done, total)


class _Cancelled(Exception):
    pass
