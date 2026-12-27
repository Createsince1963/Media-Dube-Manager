# -*- coding: utf-8 -*-
"""Logging: logs/app.log (RotatingFileHandler) + optional Qt-Handler."""
from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler

_FMT = "%(asctime)s %(levelname)-7s %(name)-28s %(message)s"
_DATEFMT = "%Y-%m-%d %H:%M:%S"


def setup_logging(log_dir: str, level: int = logging.INFO,
                  max_bytes: int = 5 * 1024 * 1024, backup_count: int = 5) -> logging.Logger:
    """Initialisiert das Root-Logging. Idempotent (doppelter Aufruf = Reset)."""
    os.makedirs(log_dir, exist_ok=True)
    root = logging.getLogger()
    for h in list(root.handlers):
        root.removeHandler(h)
        h.close()
    root.setLevel(level)

    fmt = logging.Formatter(_FMT, datefmt=_DATEFMT)
    fh = RotatingFileHandler(os.path.join(log_dir, "app.log"),
                             maxBytes=max_bytes, backupCount=backup_count,
                             encoding="utf-8")
    fh.setFormatter(fmt)
    root.addHandler(fh)

    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    root.addHandler(sh)

    logging.getLogger("PIL").setLevel(logging.WARNING)
    return root


class QtLogHandler(logging.Handler):
    """Leitet Log-Records an einen Qt-Signal-Handler (Protokoll-Seite) weiter.

    usage: handler.record_signal.connect(self._append)
    """
    def __init__(self) -> None:
        super().__init__()
        self.setFormatter(logging.Formatter(_FMT, datefmt=_DATEFMT))

    def emit(self, record: logging.LogRecord) -> None:  # pragma: no cover
        try:
            self.acquire()
            self.emit_record(record)
        finally:
            self.release()

    def emit_record(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            getattr(self, "signal", None) and self.signal.emit(record.levelname, msg)
        except Exception:
            self.handleError(record)