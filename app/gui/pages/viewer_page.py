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
    QCheckBox, QPushButton, QSplitter, QTabWidget, QVBoxLayout, QWidget,
)

from app.core import resolution
from app.core.models import MediaFile, MediaKind
from app.gui.app_context import AppContext
from app.gui.widgets.dup_grid import DuplicateGrid
from app.gui.widgets.mark_buttons import MarkButtons
from app.core.i18n import tr
from PySide6.QtGui import QImageReader

# Longest side loaded into a panel: enough to judge sharpness, bounded memory.
VIEW_MAX_PX = 4000


def _show_size(panel: QWidget, path: str) -> None:
    size = QImageReader(path).size() if path else None
    panel._info.setText(f"{size.width()} × {size.height()} px"
                        f"{resolution.oversize_note(size.width(), size.height())}"
                        if size and size.isValid() else "")


def _make_image_panel(ctx: AppContext, idx: int) -> QWidget:
    """ImageView-Panel; Fallback QLabel bei fehlendem Viewer-Modul."""
    try:
        from app.viewer.image_view import ImageView
        panel = QWidget()
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(4, 4, 4, 4)
        view = ImageView()
        lay.addWidget(view, 1)
        info = QLabel()
        info.setObjectName("Dim")
        lay.addWidget(info)
        panel._info = info
        btn = QPushButton(tr("Bild wählen …"))
        lay.addWidget(btn)

        state = {"view": view, "path": ""}

        def choose(_checked=False) -> None:
            path, _ = QFileDialog.getOpenFileName(
                panel, tr("Bild wählen"), "",
                tr("Bilder (*.jpg *.jpeg *.png);;Alle (*)"))
            if path:
                state["path"] = path
                panel._marks.set_file(0)
                view.set_image(path, VIEW_MAX_PX)
                _show_size(panel, path)

        btn.clicked.connect(choose)
        panel._choose = choose          # Typ: ignore
        panel._state = state            # Typ: ignore
        return panel
    except ImportError:
        panel = QWidget()
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(4, 4, 4, 4)
        lbl = QLabel(tr('Panel {}\n(Viewer-Modul fehlt)').format(idx + 1))
        lbl.setAlignment(Qt.AlignCenter)
        lay.addWidget(lbl, 1)
        btn = QPushButton(tr("Bild wählen …"))
        lay.addWidget(btn)
        state = {"view": None, "path": "", "label": lbl}

        def choose_fallback(_checked=False) -> None:
            path, _ = QFileDialog.getOpenFileName(
                panel, tr("Bild wählen"), "", tr("Bilder (*.jpg *.jpeg *.png);;Alle (*)"))
            if path:
                state["path"] = path
                lbl.setText(path)

        btn.clicked.connect(choose_fallback)
        panel._choose = choose_fallback
        panel._state = state
        return panel


class ViewerPage(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.panels: list[QWidget] = []
        self.sync = None
        outer = QVBoxLayout(self)
        self.tabs = QTabWidget()
        outer.addWidget(self.tabs)
        self.dup_grid = DuplicateGrid(ctx)
        self.dup_grid.open_requested.connect(self.open_file)
        self.tabs.addTab(self.dup_grid, tr("Raster: alle Dubletten"))
        compare = QWidget()
        self.tabs.addTab(compare, tr("Vergleich"))
        lay = QVBoxLayout(compare)

        top = QHBoxLayout()
        top.addWidget(QLabel("Panels:"))
        self.cmb_count = QComboBox()
        for n in (2, 3, 4):
            self.cmb_count.addItem(str(n), n)
        self.cmb_count.setCurrentIndex(0)
        top.addWidget(self.cmb_count)
        self.chk_sync = QCheckBox(tr("Zoom synchronisieren"))
        self.chk_sync.setChecked(True)
        top.addWidget(self.chk_sync)
        top.addStretch(1)
        lay.addLayout(top)

        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.grid_host, 1)

        # Video-Panel (optional unten)
        vid_box = QGroupBox(tr("Video (Fallback-Player bei MTS)"))
        vl = QHBoxLayout(vid_box)
        self.btn_video = QPushButton(tr("Video wählen …"))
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

    def refresh(self) -> None:
        self.dup_grid.refresh()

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
            panel._marks = MarkButtons(self.ctx)
            panel.layout().addWidget(panel._marks)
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
        """From the duplicates page: show the file next to its group members."""
        mf = self.ctx.repos.media.get(file_id)
        if not mf or not self.panels:
            return
        self.tabs.setCurrentIndex(1)
        if mf.kind == MediaKind.VIDEO:
            self._play_video(mf.full_path)
            return
        files = [mf]
        for gid in self.ctx.repos.groups.group_ids_for_file(file_id):
            for other in self.ctx.repos.groups.members(gid, self.ctx.scan_filter()):
                if other.id not in [f.id for f in files]:
                    files.append(other)
        wanted = min(max(len(files), 2), 4)
        if wanted > self.cmb_count.currentData():
            self.cmb_count.setCurrentIndex(self.cmb_count.findData(wanted))
        for i, panel in enumerate(self.panels):
            self._show_in_panel(panel, files[i] if i < len(files) else None)

    def _show_in_panel(self, panel: QWidget, mf: MediaFile | None) -> None:
        state = getattr(panel, "_state", None)
        if state is None:
            return
        state["path"] = mf.full_path if mf else ""
        panel._marks.set_file(mf.id if mf else 0)
        if state.get("view") is not None:
            state["view"].set_image(state["path"], VIEW_MAX_PX)
            state["view"].setToolTip(state["path"])
        if hasattr(panel, "_info"):
            _show_size(panel, state["path"])
        if state.get("label") is not None:
            state["label"].setText(state["path"])

    def _choose_video(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Video wählen"), "", tr("Videos (*.mp4 *.mts);;Alle (*)"))
        if path:
            self._play_video(path)

    def _play_video(self, path: str) -> None:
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
                QLabel(tr('(Video-Modul fehlt) {}').format(path)))