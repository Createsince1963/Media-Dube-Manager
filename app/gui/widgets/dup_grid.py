# -*- coding: utf-8 -*-
"""Grid of all duplicate groups: one row per group, one tile per file."""
from __future__ import annotations

import os

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QImageReader, QPixmap
from PySide6.QtWidgets import (
    QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from app.core import dates, resolution
from app.core.categories import CATEGORY_INFO, KIND_FILTERS, title
from app.core.models import DuplicateCategory, MediaFile, MediaKind
from app.gui.app_context import AppContext
from app.gui.widgets.group_preview import Picture
from app.gui.widgets.hover_video import HoverVideo
from app.gui.widgets.mark_buttons import MarkButtons, remove_marked
from app.organize import marks, scans
from app.organize.planner import redundant_ids
from app.viewer.image_view import load_pixmap
from app.core.i18n import tr
from app.security import defects

GROUPS_PER_PAGE = 20
COLUMNS = 5
PICTURE = QSize(300, 340)      # box; pictures keep their aspect ratio
LOAD_PX = 680                  # longest side decoded per tile


class DuplicateGrid(QWidget):
    open_requested = Signal(int)   # file_id

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.page = 0
        self.tiles: list[QFrame] = []
        self._pending: list[tuple[Picture, MediaFile]] = []
        self._timer = QTimer(self)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._load_next)

        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel(tr("Kategorie:")))
        self.cmb_cat = QComboBox()
        self.cmb_cat.addItem(tr("Alle"), "")
        for code, (name, _text) in CATEGORY_INFO.items():
            self.cmb_cat.addItem(f"{code} · {tr(name)}", code)
        top.addWidget(self.cmb_cat)
        self.cmb_kind = QComboBox()
        for label, kind in KIND_FILTERS:
            self.cmb_kind.addItem(tr(label), kind)
        top.addWidget(self.cmb_kind)
        top.addStretch(1)
        self.btn_mark_all = QPushButton(tr("Alle Dubletten zum Entfernen markieren"))
        self.btn_remove = QPushButton()
        self.btn_remove.setObjectName("Primary")
        self.btn_mark_all.clicked.connect(self._mark_all)
        self.btn_remove.clicked.connect(self._remove_marked)
        top.addWidget(self.btn_mark_all)
        top.addWidget(self.btn_remove)
        self.btn_prev = QPushButton(tr("‹ Zurück"))
        self.lbl_page = QLabel()
        self.btn_next = QPushButton(tr("Weiter ›"))
        for widget in (self.btn_prev, self.lbl_page, self.btn_next):
            top.addWidget(widget)
        lay.addLayout(top)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        lay.addWidget(self.scroll, 1)

        self.cmb_cat.currentIndexChanged.connect(self._filter_changed)
        self.cmb_kind.currentIndexChanged.connect(self._filter_changed)
        self.btn_prev.clicked.connect(lambda: self._turn(-1))
        self.btn_next.clicked.connect(lambda: self._turn(1))

    def _filter_changed(self) -> None:
        self.page = 0
        self.refresh()

    def _turn(self, step: int) -> None:
        self.page = max(0, self.page + step)
        self.refresh()

    def refresh(self) -> None:
        repos = self.ctx.repos
        code = self.cmb_cat.currentData()
        self._job_ids = self.ctx.scan_filter()     # once per page
        category = DuplicateCategory(code) if code else None
        rows, total = repos.groups.list_paged(
            self.page * GROUPS_PER_PAGE, GROUPS_PER_PAGE, category,
            kind=self.cmb_kind.currentData(),
            job_ids=self._job_ids)
        pages = max(1, (total + GROUPS_PER_PAGE - 1) // GROUPS_PER_PAGE)
        if self.page >= pages:
            self.page = pages - 1
            return self.refresh()
        self.lbl_page.setText(tr('Seite {} / {} · {} Gruppen').format(self.page + 1, pages, total))
        self.btn_prev.setEnabled(self.page > 0)
        self.btn_next.setEnabled(self.page < pages - 1)

        self._timer.stop()
        self.tiles, self._pending = [], []
        body = QWidget()
        column = QVBoxLayout(body)
        for group in rows:
            column.addWidget(self._group_row(group))
        if not rows:
            column.addWidget(QLabel(tr("Keine Dublettengruppen. Erst einen Scan starten.")))
        column.addStretch(1)
        self.scroll.setWidget(body)          # deletes the previous page
        self._update_count()
        self._timer.start()

    def _update_count(self) -> None:
        self.btn_remove.setText(
            tr('Markierte entfernen ({}) …').format(len(self._visible_marks())))

    def _visible_marks(self) -> set[int]:
        visible = scans.file_ids(self.ctx.repos, self.ctx.scan_filter())
        return visible.intersection(marks.marked_ids(self.ctx.repos))

    def _mark_all(self) -> None:
        # never mark files of scans that are not shown
        copies = redundant_ids(self.ctx.repos)
        copies &= scans.file_ids(self.ctx.repos, self.ctx.scan_filter())
        marks.mark_all_copies(self.ctx.repos, copies)
        self.refresh()

    def _remove_marked(self) -> None:
        if remove_marked(self.ctx, self):
            self.refresh()

    def _group_row(self, group) -> QFrame:
        members = self.ctx.repos.groups.members(
            group["id"], self._job_ids)
        original = group["original_file_id"]
        members.sort(key=lambda m: m.id != original)
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.addWidget(QLabel(
            tr('Gruppe {} · {} {} · {} Dateien').format(group['id'], group['category'], title(group['category']), len(members))))
        grid = QGridLayout()
        grid.setAlignment(Qt.AlignLeft)
        for index, media in enumerate(members):
            tile = self._tile(media, media.id == original)
            grid.addWidget(tile, index // COLUMNS, index % COLUMNS)
            self.tiles.append(tile)
        lay.addLayout(grid)
        return card

    def _tile(self, media: MediaFile, is_original: bool) -> QFrame:
        """Same content as a card of the duplicates page."""
        tile = QFrame()
        tile.setObjectName("TileOriginal" if is_original else "TileCopy")
        tile.setFixedWidth(PICTURE.width() + 24)
        lay = QVBoxLayout(tile)

        picture = Picture()
        picture.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        picture.setFixedSize(PICTURE)
        picture.setToolTip(media.full_path)
        lay.addWidget(picture)

        is_video = media.kind == MediaKind.VIDEO
        role = "★ Original" if is_original else tr("Dublette")
        if is_video:
            role += " · ▶ Video"
        name = QLabel()
        name.setText(name.fontMetrics().elidedText(
            f"{role} · {media.rel_path}", Qt.ElideMiddle, PICTURE.width()))
        name.setToolTip(media.full_path)
        lay.addWidget(name)
        if media.id in defects.ids(self.ctx.repos):
            broken = QLabel("⚠ " + tr("Als defekt markiert"))
            broken.setStyleSheet(f"background:{defects.RED};color:{defects.ON_RED};padding:2px 6px;")
            lay.addWidget(broken)

        facts = [f"{media.size / 1024 ** 2:.2f} MB".replace(".", ",")]
        if not is_video:
            size = QImageReader(media.full_path).size()
            if size.isValid():
                facts.insert(0, f"{size.width()} × {size.height()} px"
                                f"{resolution.oversize_note(size.width(), size.height())}")
        elif media.width:
            facts.insert(0, f"{media.width} × {media.height} px")
        facts.append(dates.format_date(dates.capture_date(media.full_path)))
        info = QLabel(" · ".join(facts))
        info.setObjectName("Dim")
        lay.addWidget(info)

        buttons = MarkButtons(self.ctx, media.id)
        buttons.changed.connect(self._update_count)
        lay.addWidget(buttons)
        enlarge = QPushButton(tr("Vergrößern"))
        enlarge.clicked.connect(
            lambda _c=False, fid=media.id: self.open_requested.emit(fid))
        lay.addWidget(enlarge)

        if is_video:
            HoverVideo(picture, media.full_path, picture.size,
                       picture.setPixmap, picture._rescale)
        self._pending.append((picture, media))
        return tile

    def _load_next(self) -> None:
        """One picture per event loop turn keeps the window responsive."""
        if not self._pending:
            self._timer.stop()
            return
        picture, media = self._pending.pop(0)
        path = media.full_path
        if media.kind == MediaKind.VIDEO:
            from app.viewer.thumbs import make_video_preview
            path = make_video_preview(media, self.ctx.paths, self.ctx.config)
        picture.set_source(load_pixmap(path, LOAD_PX) if path else QPixmap())
