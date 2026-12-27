# -*- coding: utf-8 -*-
"""Large side-by-side preview of the members of a duplicate group."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout,
    QWidget,
)

from app.core import dates
from app.core.models import MediaFile, MediaKind
from app.gui.app_context import AppContext
from app.gui.widgets.hover_video import HoverVideo
from app.gui.widgets.mark_buttons import MarkButtons
from app.viewer.image_view import load_pixmap
from app.core.i18n import tr

MAX_TILES = 4
PREVIEW_PX = 1600            # longest side loaded per tile


class Picture(QLabel):
    """Label that scales its picture to the available space."""

    def __init__(self) -> None:
        super().__init__()
        self._source = QPixmap()
        self.setAlignment(Qt.AlignCenter)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.setMinimumSize(QSize(120, 120))

    def set_source(self, pixmap: QPixmap) -> None:
        self._source = pixmap
        if pixmap.isNull():
            self.setText(tr("Keine Vorschau"))
        else:
            self._rescale()

    def _rescale(self) -> None:
        if not self._source.isNull():
            # never upscale: small files must look small
            size = self.size().boundedTo(self._source.size())
            self.setPixmap(self._source.scaled(
                size, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt)
        super().resizeEvent(event)
        self._rescale()


class GroupPreview(QWidget):
    open_requested = Signal(int)   # file_id
    marks_changed = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.tiles: list[QFrame] = []
        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(10)

    def clear(self) -> None:
        while self._lay.count():
            item = self._lay.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        self.tiles = []

    def show_files(self, files: list[MediaFile],
                   original_id: int | None) -> None:
        self.clear()
        # the original always gets a tile
        ordered = sorted(files, key=lambda f: f.id != original_id)
        for mf in ordered[:MAX_TILES]:
            tile = self._tile(mf, mf.id == original_id)
            self.tiles.append(tile)
            self._lay.addWidget(tile, 1)
        if len(files) > MAX_TILES:
            more = QLabel(tr('+ {} weitere').format(len(files) - MAX_TILES))
            more.setObjectName("Dim")
            self._lay.addWidget(more)

    def _load(self, mf: MediaFile) -> QPixmap:
        if mf.kind != MediaKind.VIDEO:
            return load_pixmap(mf.full_path, PREVIEW_PX)
        from app.viewer.thumbs import make_video_preview
        path = make_video_preview(mf, self.ctx.paths, self.ctx.config)
        return load_pixmap(path) if path else QPixmap()

    def _tile(self, mf: MediaFile, is_original: bool) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        picture = Picture()
        pixmap = self._load(mf)
        picture.set_source(pixmap)
        picture.setToolTip(mf.full_path)
        if mf.kind == MediaKind.VIDEO:
            HoverVideo(picture, mf.full_path, picture.size, picture.setPixmap,
                       picture._rescale)
        lay.addWidget(picture, 1)

        name = QLabel(("★ Original · " if is_original else tr("Dublette · "))
                      + mf.rel_path)
        name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        name.setToolTip(mf.full_path)
        lay.addWidget(name)
        facts = [f"{mf.size / 1024 ** 2:.2f} MB".replace(".", ",")]
        if mf.kind != MediaKind.VIDEO:
            from PySide6.QtGui import QImageReader
            size = QImageReader(mf.full_path).size()
            if size.isValid():
                facts.insert(0, f"{size.width()} × {size.height()} px")
        facts.append(tr("Erstellt ") + dates.format_date(
            dates.capture_date(mf.full_path)))
        info = QLabel(" · ".join(facts))
        info.setObjectName("Dim")
        lay.addWidget(info)
        buttons = MarkButtons(self.ctx, mf.id)
        buttons.changed.connect(self.marks_changed)
        lay.addWidget(buttons)
        button = QPushButton(tr("Vergrößern"))
        button.clicked.connect(
            lambda _c=False, fid=mf.id: self.open_requested.emit(fid))
        lay.addWidget(button)
        return card
