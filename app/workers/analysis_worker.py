# -*- coding: utf-8 -*-
"""AnalysisWorker — QThread für pHash-Berechnung + LSH-Gruppierung.

Verträge (Provider: Agent "scanner/duplicates", gleicher Lazy-Import-Muster-
Vertrag wie der ScanWorker — Import IM THREAD-BODY):
    app.duplicates.phash.compute_for_file(file, config, repos) -> (dhash, phash)
      (file: MediaFile; Agent-1-Vertrag. Ältere Ein-Arg-Variante wird bei
      TypeError gefallbackt.)
    app.duplicates.lsh.group_candidates(repos, config) -> Iterable[Gruppe]
      Gruppe = dict {"category", "fingerprint", "member_ids"/"members",
      "original_file_id"?} ODER schlicht eine Member-Liste (List/Tuple/int).
      group_candidates gibt NUR Kandidaten zurück; das Anlegen der Gruppen
      übernimmt dieser Worker über GroupRepo.

Eigene SQLite-Verbindung im Thread; cancelRequested-Flag + DB-Poll.

Signale:
    progress(phase, done, total)
    summary(dict)      — umbenannt wg. QThread.finished (s. ScanWorker)
    failed(message)
"""
from __future__ import annotations

import inspect
import threading
import time

from PySide6.QtCore import QThread, Signal

from app.core.config import AppConfig
from app.core.models import DuplicateCategory
from app.database.connection import connect
from app.database.repositories import Repositories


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
        """Eigentlicher Lauf; wirft bei DB-/Pipeline-Fehlern nach oben (run()
        entscheidet über Lock-Wiederholung bzw. failed-Signal)."""
        repos = Repositories(con)
        try:
            from app.duplicates.phash import compute_for_file
        except ImportError:
            self.failed.emit("app.duplicates.phash.compute_for_file "
                             "nicht verfügbar.")
            return

        # ---- Phase 1: pHash für alle ungehashten Bilder
        ids = repos.phash.unhashed_image_ids()
        total = len(ids)
        hashed = errors = 0
        self.progress.emit("phash", 0, total)
        for i, fid in enumerate(ids):
            if self._cancel.is_set():
                break
            mf = repos.media.get(fid)
            if mf is None or not mf.full_path:
                errors += 1
                continue
            try:
                result = _call_compute(compute_for_file,
                                       mf, self._config, repos)
            except Exception:               # noqa: BLE001 — je Datei robust
                errors += 1
                repos.errors.add(fid, mf.rel_path, "phash",
                                 "compute_for_file fehlgeschlagen")
                continue
            if result is None:
                # Provider meldet Dateifehler (kaputt/fehlend) und hat die
                # Fehlerzeile schon selbst geschrieben (ErrorRepo).
                errors += 1
                continue
            # F-2: compute_for_file persistiert PhashRepo.set +
            # LshRepo.replace_bands bereits — hier KEIN Doppel-Write.
            hashed += 1
            self.progress.emit("phash", i + 1, total)

        # ---- Phase 2: Gruppierung (Lazy-Import + Signature-Toleranz)
        groups_created = 0
        group_rows: list[dict] = []
        try:
            from app.duplicates.lsh import group_candidates
        except ImportError:
            group_candidates = None
        if group_candidates is not None:
            try:
                result = self._call_group_candidates(group_candidates,
                                                     repos,
                                                     self._config)
            except Exception as exc:        # noqa: BLE001
                self.failed.emit(f"group_candidates: "
                                 f"{type(exc).__name__}: {exc}")
                return
            group_rows = _normalize_groups(result, self._config)
            for g in group_rows:
                member_ids = [int(x) for x in g.get("member_ids") or []]
                if len(member_ids) < 2:
                    continue
                cat = g.get("category") or DuplicateCategory.C.value
                try:
                    category = DuplicateCategory(cat)
                except ValueError:
                    category = DuplicateCategory.C
                gid = repos.groups.create(
                    category,
                    str(g.get("fingerprint") or ""),
                    member_ids,
                    original_file_id=g.get("original_file_id"),
                    original_role=str(g.get("original_role") or "original"))
                groups_created += 1
                g["group_id"] = gid

        summary = {"hashed": hashed, "errors": errors, "total": total,
                   "groups": groups_created,
                   "candidates": len(group_rows),
                   "cancelled": self._cancel.is_set()}
        self.progress.emit("done", total, total)
        self.summary.emit(summary)

    @staticmethod
    def _call_group_candidates(fn, repos: Repositories,
                               config: AppConfig | None = None):
        """group_candidates(repos) oder group_candidates(repos, config) —
        je nach Signatur des Providers."""
        try:
            params = inspect.signature(fn).parameters
        except (TypeError, ValueError):
            return fn(repos)
        positional = [p for p in params.values()
                      if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
                      and p.default is p.empty]
        if len(positional) >= 2:
            return fn(repos, config)
        return fn(repos)


def _call_compute(fn, mf, config, repos):
    """compute_for_file — Agent-1-Vertrag (file, config, repos); Fallback auf
    die ältere Ein-Arg-Variante (path), falls der Provider nur einen Parameter
    erwartet oder TypeError wirft."""
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        params = {}
    positional = [p for p in params.values()
                  if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
    if len(positional) >= 3:
        return fn(mf, config, repos)
    if len(positional) == 2:
        return fn(mf, config)
    try:
        return fn(mf.full_path)
    except TypeError:
        return fn(mf)


def _normalize_groups(result, config: AppConfig | None = None) -> list[dict]:
    """Provider-Ausgabe auf dict-Gruppen normalisieren.

    Akzeptiert: Liste von dicts, Liste von Member-Listen, einzelne Listen,
    CandidatePair-Objekte (app.duplicates.lsh: file_a/file_b/hamming —
    der REAL-Provider von group_candidates; Review F-1), None/leer.

    CandidatePair → 2er-Gruppe; Kategorie aus der Hamming-Distanz:
    ≤ identical_max_hamming (5) → B, ≤ similar_max_hamming (10) → C,
    sonst E (Bucket-Limit-Bereich).
    """
    if result is None:
        return []
    if isinstance(result, dict) and "member_ids" in result:
        return [result]
    if isinstance(result, (int,)):
        return [{"member_ids": [result]}]
    if isinstance(result, (list, tuple)):
        identical_max = int(config.get("identical_max_hamming", 5)) \
            if config is not None else 5
        similar_max = int(config.get("similar_max_hamming", 10)) \
            if config is not None else 10
        out: list[dict] = []
        for item in result:
            if isinstance(item, dict):
                out.append(item)
            elif (hasattr(item, "file_a") and hasattr(item, "file_b")
                  and hasattr(item, "hamming")):
                # CandidatePair (dataclass) — Duck-Typing, kein Import-Zwang
                hamming = int(item.hamming)
                if hamming <= identical_max:
                    cat = DuplicateCategory.B.value
                elif hamming <= similar_max:
                    cat = DuplicateCategory.C.value
                else:
                    cat = DuplicateCategory.E.value
                out.append({"member_ids": [int(item.file_a), int(item.file_b)],
                            "category": cat, "fingerprint": ""})
            elif isinstance(item, (list, tuple, set, frozenset)):
                out.append({"member_ids": sorted(int(x) for x in item)})
            elif isinstance(item, int):
                out.append({"member_ids": [item]})
        return out
    return []