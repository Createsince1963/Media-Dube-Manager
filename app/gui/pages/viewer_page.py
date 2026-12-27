# -*- coding: utf-8 -*-
"""Viewer-Seite: 2–4 synchronisierte Bild-Panels + optionales Video-Panel.

Panels nutzen app.viewer.image_view.ImageView + ImageViewSync (Contract
Agent 2). Fehlt das Modul (noch nicht geliefert), greift ein einfacher
QLabel-Fallback, damit die Seite offscreen smoke-testbar bleibt.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
    QCheckBox, QPushButton, QSplitter, QVBoxLayout, QWidget,
)

from app.gui.app_context import AppContext


def _make_image_panel(ctx: AppContext, idx: int) -> QWidget:
    """ImageView-Panel; Fallback QLabel bei fehlendem Viewer-Modul."""
    try:
        from app.viewer.image_view import ImageView
        from app.viewer.thumbs import make_thumbnail
        panel = QWidget()
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(4, 4, 4, 4)
        view = ImageView()
        lay.addWidget(view, 1)
        btn = QPushButton("Bild wählen …")
        lay.addWidget(btn)

        state = {"view": view, "path": ""}

        def choose(_checked=False) -> None:
            path, _ = QFileDialog.getOpenFileName(
                panel, "Bild wählen", "",
                "Bilder (*.jpg *.jpeg *.png);;Alle (*)")
            if path:
                state["path"] = path
                thumb = make_thumbnail_from_path(ctx, path)
                view.set_image(thumb or path)

        btn.clicked.connect(choose)
        panel._choose = choose          # Typ: ignore
        panel._state = state            # Typ: ignore
        return panel
    except ImportError:
        panel = QWidget()
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(4, 4, 4, 4)
        lbl = QLabel(f"Panel {idx + 1}\n(Viewer-Modul fehlt)")
        lbl.setAlignment(Qt.AlignCenter)
        lay.addWidget(lbl, 1)
        btn = QPushButton("Bild wählen …")
        lay.addWidget(btn)
        state = {"view": None, "path": "", "label": lbl}

        def choose_fallback(_checked=False) -> None:
            path, _ = QFileDialog.getOpenFileName(
                panel, "Bild wählen", "", "Bilder (*.jpg *.jpeg *.png);;Alle (*)")
            if path:
                state["path"] = path
                lbl.setText(path)

        btn.clicked.connect(choose_fallback)
        panel._choose = choose_fallback
        panel._state = state
        return panel


def make_thumbnail_from_path(ctx: AppContext, path: str) -> str:
    """Thumbnail für einen beliebigen Pfad (Viewer, noch nicht in DB)."""
    try:
        from app.viewer.thumbs import make_thumbnail
        from app.core.models import MediaFile, MediaKind
        import hashlib
        key = hashlib.sha256(path.encode("utf-8")).hexdigest()[:32]
        mf = MediaFile(id=None, source_id=0, rel_path=path, full_path=path,
                       kind=MediaKind.IMAGE)
        return make_thumbnail(mf, ctx.paths, ctx.config) or ""
    except Exception:  # noqa: BLE001
        return ""


class ViewerPage(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.panels: list[QWidget] = []
        self.sync = None
        lay = QVBoxLayout(self)

        top = QHBoxLayout()
        top.addWidget(QLabel("Panels:"))
        self.cmb_count = QComboBox()
        for n in (2, 3, 4):
            self.cmb_count.addItem(str(n), n)
        self.cmb_count.setCurrentIndex(0)
        top.addWidget(self.cmb_count)
        self.chk_sync = QCheckBox("Zoom synchronisieren")
        self.chk_sync.setChecked(True)
        top.addWidget(self.chk_sync)
        top.addStretch(1)
        lay.addLayout(top)

        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.grid_host, 1)

        # Video-Panel (optional unten)
        vid_box = QGroupBox("Video (Fallback-Player bei MTS)")
        vl = QHBoxLayout(vid_box)
        self.btn_video = QPushButton("Video wählen …")
        vl.addWidget(self.btn_video)
        self.video_host = QWidget()
        self.video_layout = QHBoxLayout(self.video_host)
        self.video_layout.setContentsMargins(0, 0, 0, 0)
        vl.addWidget(self.video_host, 1)
        lay.addWidget(vid_box)

        self.cmb_count.currentIndexChanged.connect(self._rebuild)
        self.chk_sync.toggled.connect(self._apply_sync)
        self.btn_video.clicked.connect(self._choose_video)
        self._rebuild()

    # ------------------------------------------------------------------ Panels
    def _rebuild(self) -> None:
        n = self.cmb_count.currentData()
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.panels = []
        for i in range(n):
            panel = _make_image_panel(self.ctx, i)
            self.panels.append(panel)
            self.grid.addWidget(panel, i // 2, i % 2)
        self._apply_sync()

    def _apply_sync(self) -> None:
        # Alten Sync abmelden, bevor ein neuer gebaut wird (Review F-13:
        # Checkbox-OFF ließ den alten Sync funktional — deleteLater'te Panels
        # blieben in sync._views).
        if self.sync is not None:
            for panel in self.panels:
                state = getattr(panel, "_state", {})
                view = state.get("view")
                if view is not None:
                    self.sync.remove(view)
            self.sync = None
        if not self.chk_sync.isChecked():
            return
        try:
            from app.viewer.image_view import ImageViewSync
            sync = ImageViewSync()
            for panel in self.panels:
                state = getattr(panel, "_state", {})
                view = state.get("view")
                if view is not None:
                    sync.add(view)
            self.sync = sync
        except ImportError:
            self.sync = None

    def open_file(self, file_id: int) -> None:
        """Aus Dubletten-Seite: Medium in Panel 1 laden."""
        mf = self.ctx.repos.media.get(file_id)
        if not mf or not self.panels:
            return
        choose = getattr(self.panels[0], "_choose", None)
        state = getattr(self.panels[0], "_state", None)
        if state is not None:
            state["path"] = mf.full_path
            if state.get("view") is not None:
                from app.viewer.thumbs import make_thumbnail
                thumb = make_thumbnail(mf, self.ctx.paths, self.ctx.config)
                state["view"].set_image(thumb or mf.full_path)
            elif state.get("label") is not None:
                state["label"].setText(mf.full_path)

    def _choose_video(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Video wählen", "", "Videos (*.mp4 *.mts);;Alle (*)")
        if not path:
            return
        while self.video_layout.count():
            item = self.video_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        try:
            from app.viewer.video_player import VideoPlayer
            player = VideoPlayer(self.ctx.config)
            player.open(path)
            self.video_layout.addWidget(player)
        except ImportError:
            self.video_layout.addWidget(
                QLabel(f"(Video-Modul fehlt) {path}"))