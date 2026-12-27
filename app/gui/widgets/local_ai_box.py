# -*- coding: utf-8 -*-
"""Settings box: start/stop the local AI server and Claude Code."""
from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QComboBox, QGridLayout, QGroupBox, QLabel, QMessageBox, QPushButton,
    QWidget,
)

from app.ai import local_server as server
from app.gui.app_context import AppContext
from app.core.i18n import tr


class LocalAiBox(QGroupBox):
    def __init__(self, ctx: AppContext, on_engine, parent: QWidget | None = None) -> None:
        super().__init__(tr("Lokale KI starten"), parent)
        self.ctx = ctx
        self.on_engine = on_engine       # callback(base_url, model)
        self.root = server.find_root(ctx.paths.root)
        grid = QGridLayout(self)
        self.cmb_engine = QComboBox()
        for key, info in server.ENGINES.items():
            self.cmb_engine.addItem(f"{info['title']} · Port {info['port']}", key)
        self.cmb_engine.setCurrentIndex(max(0, self.cmb_engine.findData(
            ctx.repos.settings.get("ai_engine", "basalt"))))
        self.lbl_state = QLabel("")
        grid.addWidget(self.cmb_engine, 0, 0)
        grid.addWidget(self.lbl_state, 0, 1, 1, 2)
        actions = ((tr("Server starten"), self._start), (tr("Server stoppen"), self._stop),
                   (tr("Claude Code lokal"), self._claude),
                   (tr("Local AI Start öffnen"), self._launcher),
                   (tr("Diese KI für „KI bewerten“ nutzen"), self._use))
        for index, (text, slot) in enumerate(actions):
            button = QPushButton(text)
            button.clicked.connect(lambda _c=False, fn=slot: self._guard(fn))
            grid.addWidget(button, 1 + index // 3, index % 3)
        path = QLabel(tr('Startdateien: {}').format(self.root))
        path.setObjectName("Dim")
        grid.addWidget(path, 3, 0, 1, 3)
        self.cmb_engine.currentIndexChanged.connect(self.update_state)
        self.timer = QTimer(self)
        self.timer.setInterval(3000)
        self.timer.timeout.connect(self.update_state)

    def showEvent(self, event) -> None:  # noqa: N802 (Qt)
        super().showEvent(event)
        self.update_state()
        self.timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802 (Qt)
        super().hideEvent(event)
        self.timer.stop()

    def engine(self) -> str:
        return self.cmb_engine.currentData()

    def update_state(self) -> None:
        text = {"off": tr("○ aus"), "loading": tr("◌ lädt …"), "ready": tr("● bereit")}
        self.lbl_state.setText(text[server.state(self.engine())])

    def _guard(self, action) -> None:
        try:
            self.ctx.repos.settings.set("ai_engine", self.engine())
            action()
        except Exception as error:  # noqa: BLE001 - show, do not crash
            QMessageBox.warning(self, tr("Lokale KI"), str(error))
        self.update_state()

    def _start(self) -> None:
        server.start_server(self.root, self.engine())

    def _claude(self) -> None:
        server.start_claude(self.root, self.engine(), "")

    def _launcher(self) -> None:
        server.open_launcher(self.root)

    def _use(self) -> None:
        info = server.ENGINES[self.engine()]
        self.on_engine(f"http://127.0.0.1:{info['port']}", info["model"])

    def _stop(self) -> None:
        processes = server.server_processes(self.engine())
        title = server.ENGINES[self.engine()]["title"]
        if not processes:
            QMessageBox.information(self, tr("Lokale KI"),
                                    tr('Kein {}-Server gefunden.').format(title))
            return
        names = ", ".join(f"{name} (PID {pid})" for pid, name in processes)
        answer = QMessageBox.question(
            self, tr('{} stoppen').format(title),
            tr('Beenden: {}\n\nLaufende Claude-Sitzungen auf diesem Server verlieren die Verbindung. Jetzt stoppen?').format(names))
        if answer == QMessageBox.Yes:
            server.stop(processes)
