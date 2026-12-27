# -*- coding: utf-8 -*-
"""Protokoll-Seite: Live-Log (QtLogHandler) + Suche im Dateilog."""
from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLineEdit, QPlainTextEdit, QPushButton,
    QVBoxLayout, QWidget,
)

from app.core.logging_setup import QtLogHandler
from app.gui.app_context import AppContext
from app.core.i18n import tr

_MAX_LINES = 5000


class LogsPage(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        lay = QHBoxLayout(self)

        self.edit = QPlainTextEdit()
        self.edit.setReadOnly(True)
        self.edit.setMaximumBlockCount(_MAX_LINES)
        lay.addWidget(self.edit, 1)

        side = QWidget()
        sl = QVBoxLayout(side)
        sl.setContentsMargins(6, 0, 0, 0)
        self.ed_filter = QLineEdit()
        self.ed_filter.setPlaceholderText(tr("Filter (Text) …"))
        sl.addWidget(self.ed_filter)
        self.cmb_level = QComboBox()
        self.cmb_level.addItems((tr("ALLE"), "DEBUG", "INFO", "WARNING", "ERROR"))
        sl.addWidget(self.cmb_level)
        self.chk_pause = QPushButton(tr("Pausieren"))
        self.chk_pause.setCheckable(True)
        sl.addWidget(self.chk_pause)
        self.btn_clear = QPushButton(tr("Leeren"))
        sl.addWidget(self.btn_clear)
        self.btn_file = QPushButton(tr("app.log öffnen"))
        self.btn_file.clicked.connect(self._open_file)
        sl.addWidget(self.btn_file)
        sl.addStretch(1)
        lay.addWidget(side)

        # Log-Handler an Root-Logger hängen
        self.handler = QtLogHandler()
        self.handler.signal = _RecordSignal()
        self.handler.signal.connect(self._append)  # type: ignore[attr-defined]
        logging.getLogger().addHandler(self.handler)

        self.btn_clear.clicked.connect(self.edit.clear)
        self.ed_filter.textChanged.connect(self._reapply)
        self.cmb_level.currentTextChanged.connect(self._reapply)

        self._buffer: list[tuple[str, str]] = []

    # ------------------------------------------------------------------ Log
    def _append(self, levelname: str, msg: str) -> None:
        self._buffer.append((levelname, msg))
        if self.chk_pause.isChecked():
            return
        if self._matches(levelname, msg):
            self.edit.appendPlainText(msg)

    def _matches(self, level: str, msg: str) -> bool:
        want = self.cmb_level.currentText()
        order = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40}
        if self.cmb_level.currentIndex() > 0 and order.get(level, 20) < order.get(want, 0):
            return False
        filt = self.ed_filter.text().strip().lower()
        return (not filt) or (filt in msg.lower())

    def _reapply(self) -> None:
        self.edit.clear()
        for level, msg in self._buffer:
            if self._matches(level, msg):
                self.edit.appendPlainText(msg)

    def _open_file(self) -> None:
        path = self.ctx.paths.log_file
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                tail = f.read()[-200_000:]
            self.edit.setPlainText(tail)
        except OSError as e:
            self.edit.setPlainText(tr('(app.log nicht lesbar: {})').format(e))


class _RecordSignal:
    """Minimaler Signal-Adapter, damit QtLogHandler ohne PySide6-Signal
    im Core-Modul auskommt (core bleibt Qt-frei)."""
    def __init__(self) -> None:
        self._callbacks = []

    def connect(self, fn) -> None:
        self._callbacks.append(fn)

    def emit(self, levelname: str, msg: str) -> None:
        for fn in self._callbacks:
            fn(levelname, msg)