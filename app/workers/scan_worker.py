# -*- coding: utf-8 -*-
"""ScanWorker — QThread, der die Scan-/Hash-Pipeline umhüllt.

Vertrag: app/duplicates/pipeline.run_pipeline(repos, config, job_id) -> dict
(Provider: Agent "scanner/duplicates"). Der Import passiert IM THREAD-BODY
(lazy), damit Unit-Tests ohne Pipeline laufen (Monkeypatch von
app.duplicates.pipeline oder Summary-Pfad).

Eigene SQLite-Verbindung im Thread (connect pro Thread — sqlite3-Connections
sind nicht thread-crossing). Abbruch: cancel(job_id) setzt das Flag und
schreibt scan_jobs.cancel_requested=1 (die Pipeline pollt die DB).

Signale:
    progress(job_id, phase, found, hashed, errors)
    summary(dict)      — "finished(summary)"; umbenannt, weil QThread.finished
                         (thread-intern) bereits existiert
    failed(message)
"""
from __future__ import annotations

import threading
import time

from PySide6.QtCore import QThread, Signal

from app.core.config import AppConfig
from app.database.connection import connect
from app.database.repositories import Repositories, ScanJobRepo


class ScanWorker(QThread):
    progress = Signal(int, str, int, int, int)   # job, phase, found, hashed, err
    summary = Signal(dict)
    failed = Signal(str)
    step = Signal(str, int, int)                 # live: phase, done, total

    def __init__(self, db_path: str, config: AppConfig, job_id: int,
                 parent=None, options=None) -> None:
        super().__init__(parent)
        self._options = options
        self._db_path = db_path
        self._config = config
        self._job_id = int(job_id)
        self._cancel = threading.Event()
        self._last_tick = ("", 0.0)
        # Signale aus dem Worker-Thread: ohne Event-Loop verwirft Qt
        # Queued-Emissions. Ein Direct-Connect-Slot sammelt sie, drain_signals()
        # (Main-Thread, nach wait()) emittiert sie erneut — dann sieht auch
        # ein QSignalSpy alles.
        self._pending: list[tuple[str, tuple]] = []
        self._lock = threading.Lock()
        self.progress.connect(lambda *a: self._queue("progress", a))
        self.summary.connect(lambda *a: self._queue("summary", a))
        self.failed.connect(lambda *a: self._queue("failed", a))
        # DB: EINE Verbindung pro Worker-Lauf. cancel() schreibt das
        # Cancel-Flag nicht über eine eigene Verbindung (WAL-Reader hält
        # dann ein Read-Lock, der den Thread-Write blockt → "database is
        # locked"), sondern legt das Flag in die Run-Queue (FIFO mit
        # run-Signal) — der Thread wendet es VOR der Pipeline an.
        self._ops: list[str] = []
        self._op_lock = threading.Lock()

    # ------------------------------------------------------------ Abbruch
    def cancel(self, job_id: int | None = None) -> None:
        """Cancel-Flag (Thread) + DB-Flag via Run-Queue (Pipeline pollt
        scan_jobs). Vor einem laufenden Lauf gewendet, danach beim nächsten
        Lauf angewendet — der Thread besitzt die einzige DB-Verbindung."""
        self._cancel.set()
        jid = job_id if job_id is not None else self._job_id
        if jid:
            with self._op_lock:
                self._ops.append("cancel")

    @property
    def cancel_requested(self) -> bool:
        return self._cancel.is_set()

    # ------------------------------------------------------------ Signale
    def _queue(self, name: str, args: tuple) -> None:
        """Direct-Connect-Slot — empfängt JEDE Emission unabhängig vom Thread."""
        with self._lock:
            self._pending.append((name, args))

    def drain_signals(self) -> None:
        """Gesammelte Signale im aktuellen (Main-)Thread erneut emittieren."""
        with self._lock:
            items, self._pending = self._pending, []
        for name, args in items:
            getattr(self, name).emit(*args)

    def _on_tick(self, phase: str, done: int, total: int) -> None:
        """Throttled live progress from inside the pipeline."""
        now = time.monotonic()
        last_phase, last_time = self._last_tick
        if phase != last_phase or done == total or now - last_time >= 0.1:
            self._last_tick = (phase, now)
            self.step.emit(phase, done, total)

    # ------------------------------------------------------------ Lauf
    def run(self) -> None:
        busy = int(self._config.get("db_busy_timeout_ms", 5000))
        con = connect(self._db_path, busy)
        try:
            repos = Repositories(con)
            repos.jobs.cancel_event = self._cancel
            repos.jobs.on_tick = self._on_tick
            # Vorab gesammelte cancel()-Aufrufe anwenden (eigene Verbindung
            # wäre ein zweiter WAL-Writer → Lock). Danach Flag-Reset für
            # eventuelle weitere Läufe.
            while True:
                with self._op_lock:
                    op, self._ops = (self._ops[0], self._ops[1:]) \
                        if self._ops else (None, self._ops)
                if op != "cancel" or not self._job_id:
                    break
                ScanJobRepo(con).request_cancel(self._job_id)
            self._emit_progress(repos)

            # Lazy-Import:Pipeline (zweiter Agent liefert sie parallel)
            try:
                from app.duplicates.pipeline import run_pipeline
            except ImportError:
                self.failed.emit(
                    "app.duplicates.pipeline nicht verfügbar "
                    "(run_pipeline fehlt).")
                return

            try:
                extra = {} if self._options is None \
                    else {"options": self._options}
                result = run_pipeline(repos, self._config, self._job_id,
                                      **extra)
            except Exception as exc:            # noqa: BLE001 — Worker-Contract
                self.failed.emit(f"{type(exc).__name__}: {exc}")
                return

            summary = dict(result) if isinstance(result, dict) else \
                {"result": result}
            summary.setdefault("job_id", self._job_id)
            if "cancelled" not in summary:
                summary["cancelled"] = self._cancel.is_set()
            if self._job_id:
                # Flag nachweislich gelesen → für den NÄCHSTEN Lauf zurücksetzen.
                ScanJobRepo(con).clear_cancel(self._job_id)
            self._emit_progress(repos)
            self.summary.emit(summary)
        except Exception as exc:                # noqa: BLE001
            self.failed.emit(f"{type(exc).__name__}: {exc}")
        finally:
            con.close()

    def _emit_progress(self, repos: Repositories) -> None:
        """Fortschritt direkt aus der DB (ScanJobRepo.update_progress ist die
        einzige Quelle — der Worker liest nur, schreibt keine Counter)."""
        job = repos.jobs.get(self._job_id) if self._job_id else None
        phase = job.phase.value if job else "enumerate"
        self.progress.emit(
            self._job_id, phase,
            job.files_found if job else 0,
            job.files_hashed if job else 0,
            job.files_error if job else 0)