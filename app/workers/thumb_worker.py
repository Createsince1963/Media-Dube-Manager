# -*- coding: utf-8 -*-
"""ThumbPool + ThumbWorker — Thumbnail-Erzeugung im QThreadPool.

ThumbWorker (QRunnable) erzeugt ein Thumbnail (app.viewer.thumbs.
make_thumbnail) und meldet über einen Callback (file_id, thumb_path) zurück.
ThumbPool bündelt QThreadPool + QObject-Emitter: der Callback läuft im
Worker-Thread, emittiert aber das Pool-Signal thumb_ready — Qt liefert es
per Queued-Connection an den (Main-Thread-)Empfänger.

Nutzung:
    pool = ThumbPool(paths, config)
    pool.thumb_ready.connect(on_thumb)      # int file_id, str thumb_path
    pool.submit(media_file)
    pool.wait()
"""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from app.core.config import AppConfig
from app.core.models import MediaFile
from app.core.paths import ApplicationPaths
from app.viewer.thumbs import make_thumbnail


class ThumbWorker(QRunnable):
    """Ein Thumbnail-Job (QRunnable — kein QObject, daher Callback)."""

    def __init__(self, media: MediaFile, paths: ApplicationPaths,
                 config: AppConfig,
                 callback=None) -> None:
        super().__init__()
        self.media = media
        self.paths = paths
        self.config = config
        self.callback = callback      # fn(file_id: int, thumb_path: str) | None
        self.result: str | None = None

    def run(self) -> None:
        self.result = make_thumbnail(self.media, self.paths, self.config)
        if self.callback and self.result:
            fid = self.media.id
            if fid is not None:
                self.callback(int(fid), self.result)


class ThumbPool(QObject):
    """QThreadPool-Wrapper mit Signal für threaded Thumbnail-Nachrichten."""
    thumb_ready = Signal(int, str)    # file_id, thumb_path

    def __init__(self, paths: ApplicationPaths, config: AppConfig,
                 max_threads: int = 4, parent=None) -> None:
        super().__init__(parent)
        self._paths = paths
        self._config = config
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(max(1, int(max_threads)))
        self._active = 0
        self._results: list[tuple[int, str]] = []
        # Re-Emission der queued Signale im Main-Thread (drain_signals):
        # ohne Event-Loop verwirft Qt Queued-Emissions sonst.
        self._pending: list[tuple[int, str]] = []
        self._lock = threading.Lock()
        self.thumb_ready.connect(self._queue)

    @property
    def pool(self) -> QThreadPool:
        return self._pool

    @property
    def results(self) -> list[tuple[int, str]]:
        """Alle bisher gemeldeten (file_id, thumb_path) — auch ohne Event-Loop
        (der Callback läuft im Worker-Thread und schreibt hier hinein)."""
        return list(self._results)

    def submit(self, media: MediaFile) -> ThumbWorker:
        """Einen Thumbnail-Job einreihen."""
        worker = ThumbWorker(media, self._paths, self._config,
                             callback=self._on_result)
        with self._lock:  # Review F-14: submit (Main) vs. _on_result (Worker)
            self._active += 1
        self._pool.start(worker)
        return worker

    def submit_many(self, medias: list[MediaFile]) -> None:
        for m in medias:
            self.submit(m)

    def wait(self, msecs: int = -1) -> bool:
        """Auf alle Jobs warten (Pool-Barrier)."""
        return self._pool.waitForDone(msecs)

    def drain_signals(self) -> None:
        """Gesammelte thumb_ready-Args im aktuellen (Main-)Thread erneut
        emittieren — für Tests ohne Event-Loop."""
        with self._lock:
            items, self._pending = self._pending, []
        for args in items:
            self.thumb_ready.emit(*args)

    # ------------------------------------------------------------ intern
    def _on_result(self, file_id: int, thumb_path: str) -> None:
        """Läuft im Worker-Thread → Emission: Direct-Connect füllt die
        _queue (drain_signals), Queued-Connect liefert dem Main-Thread."""
        with self._lock:  # Review F-14
            self._active -= 1
            self._results.append((file_id, thumb_path))
        self.thumb_ready.emit(file_id, thumb_path)

    def _queue(self, file_id: int, thumb_path: str) -> None:
        """Recv-Slot der internen Re-Emissions-Brücke."""
        with self._lock:
            self._pending.append((file_id, thumb_path))